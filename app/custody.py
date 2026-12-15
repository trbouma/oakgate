"""Durable encrypted custody, independent of ephemeral sign-in sessions."""
from app.localization import N_
from app.currency_rates import CURRENCY_METADATA
import hashlib
import re
import json
import secrets
from app.database import Database, INTEGRITY_ERRORS, StorageError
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


def resolve_wallet_owner(user):
    """Return the storage key for a trusted identity, including before setup.

    Existing wallets use the account key directly. This lookup neither creates
    a wallet nor establishes that it is active. Callers still check that.
    """
    return identity_key(user)


def wallet_context(user):
    """Bind a short-lived verification to both the principal and its wallet."""
    return {'account_key': identity_key(user), 'owner': resolve_wallet_owner(user)}


def matches_wallet_context(user, context):
    # In-flight verifications from older versions stored only the shared key.
    owner = context.get('owner')
    return (owner is not None and identity_key(user) == context.get('account_key', owner)
            and resolve_wallet_owner(user) == owner)


class CustodyStore:
    def __init__(self, directory, encryption_key, *, database_url=None):
        self.cipher = Fernet(encryption_key)
        self.database = Database(directory, database_url)
        self.path = self.database.path
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT p.normalized_handle,p.owner FROM user_preferences p JOIN wallets w ON p.owner=w.owner WHERE w.status='active' ON CONFLICT DO NOTHING")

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
        token = secrets.token_urlsafe(24)
        with closing(self.connect()) as db, db:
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
        with closing(self.connect()) as db, db:
            db.execute("UPDATE wallets SET lease=NULL,lease_until=0,status=CASE WHEN ? <> 0 THEN 'active' ELSE status END WHERE owner=? AND lease=?",
                       (int(active), owner, token))
            db.execute("INSERT INTO lightning_handles(normalized_handle,owner) SELECT p.normalized_handle,p.owner FROM user_preferences p JOIN wallets w ON p.owner=w.owner WHERE p.owner=? AND w.status='active' ON CONFLICT DO NOTHING", (owner,))
