"""Durable encrypted custody, independent of ephemeral sign-in sessions."""
from app.localization import N_
from app.currency_rates import CURRENCY_METADATA
import hashlib
import logging
import re
import json
import secrets
from app.database import Database, INTEGRITY_ERRORS, StorageError
from app.migrations import bearer
from app.migrations.wallet_bindings import check_coverage
import time
from contextlib import closing

from cryptography.fernet import Fernet
from app.localization import SUPPORTED_LANGUAGES, supported_language


class AlreadyConnected(Exception):
    pass


class HandleTaken(Exception):
    pass


class Busy(Exception):
    pass


def identity_key(user):
    """Stable identifier of the authenticated issuer and subject."""
    return hashlib.sha256(json.dumps([user['iss'], user['sub']], separators=(',', ':')).encode()).hexdigest()


class _WalletPrincipal(dict):
    """Request-only copy. The resolved owner is never a claim or session field."""
    __slots__ = ('wallet_owner',)

    def __init__(self, user, owner):
        super().__init__(user)
        self.wallet_owner = owner


def resolve_wallet_owner(user):
    """Read the server resolution or use the original Phase 1 identity."""
    if isinstance(user, _WalletPrincipal):
        return user.wallet_owner
    return identity_key(user)


def binding_owner(db, account):
    """Read both directions in one snapshot. Revision 0002 allows only A -> A."""
    row = db.execute("""SELECT
        (SELECT owner FROM wallet_bindings WHERE account_key=?) AS bound_owner,
        (SELECT account_key FROM wallet_bindings WHERE owner=?) AS bound_account,
        (SELECT status FROM wallets WHERE owner=?) AS wallet_status""",
        (account, account, account)).fetchone()
    owner = row['bound_owner']
    if owner is None and row['bound_account'] is None and row['wallet_status'] is None:
        # Reserved setup key only. Creation still inserts both rows atomically.
        return account
    if (owner != account or row['bound_account'] != account
            or row['wallet_status'] not in ('active', 'pending')):
        raise StorageError('Wallet binding unavailable')
    return owner


def wallet_context(user):
    """Bind a short-lived verification to both the principal and its wallet."""
    return {'account_key': identity_key(user), 'owner': resolve_wallet_owner(user)}


def matches_wallet_context(user, context):
    # In-flight verifications from older versions stored only the shared key.
    owner = context.get('owner')
    return (owner is not None and identity_key(user) == context.get('account_key', owner)
            and resolve_wallet_owner(user) == owner)


class CustodyStore:
    def __init__(self, directory, encryption_key, *, database_url=None, explicit_bindings=False, sync_handles=True):
        self.cipher = Fernet(encryption_key)
        self.database = Database(directory, database_url)
        self.path = self.database.path
        self.explicit_bindings = explicit_bindings
        if explicit_bindings or self.database.has_bearer_storage:
            try:
                if not self.database.has_bindings:
                    raise StorageError('Explicit resolution requires revision 0002')
                with closing(self.connect()) as db:
                    if self.database.has_bearer_storage:
                        bearer.check_storage(db.execute)
                    else:
                        check_coverage(db.execute)
            except Exception:
                self.database.close()
                raise
            if explicit_bindings:
                logging.getLogger('uvicorn.error.oakgate.bindings').info('wallet_resolution explicit ready')
        if not sync_handles:
            return
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT p.normalized_handle,p.owner FROM user_preferences p JOIN wallets w ON p.owner=w.owner WHERE w.status='active' ON CONFLICT DO NOTHING")

    def principal(self, user, *, db=None):
        """Always start from issuer and subject, including for card rechecks."""
        if not self.explicit_bindings:
            return user
        account = identity_key(user)
        if db is None:
            with closing(self.connect()) as connection:
                owner = binding_owner(connection, account)
        else:
            owner = binding_owner(db, account)
        return _WalletPrincipal(user, owner)

    def preference(self, owner):
        with closing(self.connect()) as db:
            row = db.execute('SELECT handle FROM user_preferences WHERE owner=?', (owner,)).fetchone()
        return row['handle'] if row else ''

    def language(self, owner):
        with closing(self.connect()) as db:
            row = db.execute('SELECT language FROM user_display_preferences WHERE owner=?', (owner,)).fetchone()
        return supported_language(row['language']) if row else 'en'

    def currency(self, owner, default='USD'):
        with closing(self.connect()) as db:
            row = db.execute('SELECT currency FROM user_currency_preferences WHERE owner=?', (owner,)).fetchone()
        return row['currency'] if row and row['currency'] in CURRENCY_METADATA else default

    def social_npub(self, owner):
        with closing(self.connect()) as db:
            row = db.execute('SELECT npub FROM user_social_preferences WHERE owner=?', (owner,)).fetchone()
        return row['npub'] if row else ''

    def ensure_default_handle(self, owner, candidate):
        """Allocate once, atomically, without replacing a user's chosen handle."""
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT handle FROM user_preferences WHERE owner=?', (owner,)).fetchone()
            if existing:
                return existing['handle']
            for attempt in range(1000):
                handle = candidate(attempt=attempt)
                reserved = db.execute('SELECT owner FROM lightning_handles WHERE normalized_handle=?', (handle,)).fetchone()
                if reserved and reserved['owner'] != owner:
                    continue
                if db.execute('SELECT 1 FROM user_preferences WHERE normalized_handle=?', (handle,)).fetchone():
                    continue
                db.execute('INSERT INTO user_preferences(owner,handle,normalized_handle) VALUES(?,?,?)',
                           (owner, handle, handle))
                db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT ?,owner FROM wallets WHERE owner=? AND status='active' ON CONFLICT DO NOTHING", (handle, owner))
                return handle
            raise HandleTaken

    def save_handle(self, owner, handle, *, language=None, currency=None, social_npub=None, account_key=None):
        # Display settings can exist before a wallet is connected.
        if account_key is None:
            account_key = owner
        if social_npub is not None:
            from app.identity import social_public_identity
            social_npub = social_npub.strip()
            if social_npub:
                social_npub = social_public_identity(social_npub)['npub']
        if currency is not None and currency not in CURRENCY_METADATA:
            raise ValueError(N_('Choose a supported currency.'))
        if language is not None and language not in SUPPORTED_LANGUAGES:
            raise ValueError(N_('Choose a supported language.'))
        handle = handle.strip()
        if handle and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{2,31}', handle):
            raise ValueError('Use 3–32 letters, numbers, hyphens or underscores, starting with a letter or number.')
        try:
            with closing(self.connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                if social_npub is not None:
                    if social_npub:
                        db.execute('INSERT INTO user_social_preferences(owner,npub) VALUES(?,?) '
                                   'ON CONFLICT(owner) DO UPDATE SET npub=excluded.npub', (owner, social_npub))
                    else:
                        db.execute('DELETE FROM user_social_preferences WHERE owner=?', (owner,))
                if currency is not None:
                    db.execute('INSERT INTO user_currency_preferences(owner,currency) VALUES(?,?) '
                               'ON CONFLICT(owner) DO UPDATE SET currency=excluded.currency', (account_key, currency))
                if language is not None:
                    db.execute('INSERT INTO user_display_preferences(owner,language) VALUES(?,?) '
                               'ON CONFLICT(owner) DO UPDATE SET language=excluded.language', (account_key, language))
                reserved = db.execute('SELECT owner FROM lightning_handles WHERE normalized_handle=?', (handle.lower(),)).fetchone()
                if reserved and reserved['owner'] != owner:
                    raise HandleTaken
                if not handle:
                    db.execute('DELETE FROM user_preferences WHERE owner=?', (owner,))
                else:
                    db.execute('INSERT INTO user_preferences(owner,handle,normalized_handle) VALUES(?,?,?) '
                               'ON CONFLICT(owner) DO UPDATE SET handle=excluded.handle,normalized_handle=excluded.normalized_handle',
                               (owner, handle, handle.lower()))
                    db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT ?,owner FROM wallets WHERE owner=? AND status='active' ON CONFLICT DO NOTHING", (handle.lower(), owner))
        except INTEGRITY_ERRORS:
            raise HandleTaken from None

    def personal_wallet_owner(self, npub):
        """Exact Acorn wallet lookup. Social keys and bearer allocations are not payment aliases."""
        wallet_id = hashlib.sha256(npub.encode()).hexdigest()
        with closing(self.connect()) as db:
            row = db.execute("SELECT owner,status FROM wallets WHERE wallet_id=?", (wallet_id,)).fetchone()
            if not row:
                return None
            # Never let an ineligible local wallet fall through to relay lookup.
            if row['status'] != 'active' or not re.fullmatch('[0-9a-f]{64}', row['owner']):
                raise ValueError('Unavailable local wallet')
            if self.database.has_bindings:
                return binding_owner(db, row['owner'])
            return row['owner']

    def address_owner(self, handle):
        # Once advertised for payments, a handle cannot be reassigned to someone
        # else. Renaming/removing it disables discovery but preserves reservation.
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT p.owner FROM user_preferences p JOIN wallets w ON p.owner=w.owner WHERE p.normalized_handle=? AND w.status='active'", (handle,)).fetchone()
            if not row:
                return None
            db.execute('INSERT INTO lightning_handles(normalized_handle,owner) VALUES(?,?) ON CONFLICT DO NOTHING', (handle, row['owner']))
            reserved = db.execute('SELECT owner FROM lightning_handles WHERE normalized_handle=?', (handle,)).fetchone()
            if reserved['owner'] != row['owner']:
                raise HandleTaken
            return row['owner']

    def connect(self):
        return self.database.connect()

    def seal(self, owner, material):
        return self.cipher.encrypt(json.dumps({'owner': owner, 'material': material}).encode())

    def get(self, owner):
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM wallets WHERE owner=?', (owner,)).fetchone()
        if row is None:
            return None
        payload = json.loads(self.cipher.decrypt(row['encrypted']))
        if payload['owner'] != owner:
            raise ValueError('Custody identity mismatch')
        return {'material': payload['material'], 'status': row['status']}

    def insert(self, owner, material, status):
        if self.database.has_bearer_storage and not re.fullmatch('[0-9a-f]{64}', owner):
            raise StorageError('Personal wallet requires an account key')
        wallet_id = hashlib.sha256(material['npub'].encode()).hexdigest()
        try:
            with closing(self.connect()) as db, db:
                db.execute('INSERT INTO wallets(owner,wallet_id,encrypted,status) VALUES(?,?,?,?)',
                           (owner, wallet_id, self.seal(owner, material), status))
                if self.database.has_bindings:
                    # Phase 2 mirrors the legacy key in the same transaction.
                    try:
                        db.execute('INSERT INTO wallet_bindings(account_key,owner) VALUES(?,?)', (owner, owner))
                    except INTEGRITY_ERRORS as exc:
                        raise StorageError('Wallet binding could not be created') from exc
                if status == 'active':
                    db.execute('INSERT INTO lightning_handles(normalized_handle,owner) SELECT normalized_handle,owner FROM user_preferences WHERE owner=? ON CONFLICT DO NOTHING', (owner,))
        except INTEGRITY_ERRORS:
            raise AlreadyConnected from None

    def acquire(self, owner):
        if self.database.has_bearer_storage and owner.startswith('bearer:'):
            raise StorageError('Bearer setup is disabled')
        token = secrets.token_urlsafe(24)
        with closing(self.connect()) as db, db:
            if self.database.has_gift_storage:
                from app.gift_reservations import credit_pending, reserved
                db.execute('BEGIN IMMEDIATE')
                if reserved(db, owner) or credit_pending(db, owner):
                    raise Busy
            changed = db.execute('UPDATE wallets SET lease=?,lease_until=? WHERE owner=? AND lease_until<?',
                                 (token, time.time() + 90, owner, time.time())).rowcount
        if not changed:
            raise Busy
        return token

    def renew(self, owner, token):
        """Extend only our unexpired lease; never resurrect or steal ownership."""
        now = time.time()
        with closing(self.connect()) as db, db:
            changed = db.execute(
                'UPDATE wallets SET lease_until=? WHERE owner=? AND lease=? AND lease_until>?',
                (now + 90, owner, token, now)).rowcount
        if not changed:
            raise Busy

    def release(self, owner, token, active=False):
        if self.database.has_bearer_storage and active and owner.startswith('bearer:'):
            raise StorageError('Bearer activation is disabled')
        with closing(self.connect()) as db, db:
            db.execute("UPDATE wallets SET lease=NULL,lease_until=0,status=CASE WHEN ? <> 0 THEN 'active' ELSE status END WHERE owner=? AND lease=?",
                       (int(active), owner, token))
            db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT p.normalized_handle,p.owner FROM user_preferences p JOIN wallets w ON p.owner=w.owner WHERE p.owner=? AND w.status='active' ON CONFLICT DO NOTHING", (owner,))
