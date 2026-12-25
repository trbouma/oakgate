"""Acorn Connect consent ledger. No wallet material or record I/O here."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets
import time

from app.custody import binding_owner
from app.database import DATABASE_ERRORS

PERMISSIONS = {
    'preferences.read': 'Read preferences',
    'preferences.create': 'Create preferences',
    'preferences.update': 'Update preferences',
    'report.list': 'List report metadata',
    'report.read': 'Read reports',
    'report.create': 'Save new reports',
}
REQUEST_SECONDS = 300
GRANT_ROWS = """r.*, a.name, a.origin, a.disabled_at, a.permissions AS ceiling,
                  d.approved, d.allowed, d.decided_at, v.revoked_at
           FROM acorn_connect.requests r JOIN acorn_connect.applications a USING(app_id)
           LEFT JOIN acorn_connect.decisions d USING(id)
           LEFT JOIN acorn_connect.revocations v USING(id)"""


QUERY = 'SELECT ' + GRANT_ROWS
PAIR_QUERY = ('SELECT p.id AS pair_id, p.session_ref, t.redeemed_at, ' + GRANT_ROWS + """
              LEFT JOIN acorn_connect.pairings p ON p.id=r.id
              LEFT JOIN acorn_connect.receipts t ON t.id=r.id""")


class Refused(Exception):
    """No authorization. Do not disclose which binding failed to the caller."""


def scopes(values, ceiling=PERMISSIONS):
    values = tuple(values)
    if (not values or not all(isinstance(v, str) for v in values)
            or len(set(values)) != len(values) or not set(values) <= set(ceiling)):
        raise Refused
    return ' '.join(sorted(values))


def digest(secret):
    if not isinstance(secret, str) or not re.fullmatch('[a-f0-9]{64}', secret):
        raise Refused
    return sha256(secret.encode()).hexdigest()


def authenticate(db, app_id, secret, origin):
    app = db.execute('SELECT * FROM acorn_connect.applications WHERE app_id=?', (app_id,)).fetchone()
    if (not app or app['disabled_at'] is not None or app['origin'] != origin
            or not secrets.compare_digest(app['digest'], digest(secret))):
        raise Refused
    return app


def check_wallet(db, owner, wallet_id):
    row = db.execute("SELECT wallet_id FROM wallets WHERE owner=? AND status='active'",
                     (binding_owner(db, owner),)).fetchone()
    if not row or row['wallet_id'] != wallet_id:
        raise Refused


def waiting(row):
    return row.get('pair_id') is not None and row['redeemed_at'] is None


def expiry(row):
    if row['approved'] and not waiting(row):
        return row['decided_at'] + row['days'] * 86400
    return row['created_at'] + REQUEST_SECONDS


def status(row, now):
    if row['revoked_at'] is not None:
        return 'Revoked'
    if row['approved'] is False:
        return 'Denied'
    if row['disabled_at'] is not None or row['version'] != 1:
        return 'Disabled'
    if now >= expiry(row):
        return 'Expired'
    if not row['approved']:
        return 'Pending'
    return 'Approved' if waiting(row) else 'Active'


@dataclass(frozen=True)
class Collection:
    wallet_id: str
    app_id: str
    account_ref: str


class Connect:
    def __init__(self, store, issuer):
        self.store = store
        self.issuer = issuer
        self.query = QUERY
        self.pairing = False

    def request_access(self, *, owner, wallet_id, app_id, origin, secret, account_ref, permissions, days):
        """Internal only. Pairing must supply the wallet from a verified invitation."""
        with closing(self.store.connect()) as db, db:
            return self._request(db, owner, wallet_id, app_id, origin, secret, account_ref, permissions, days)

    def _request(self, db, owner, wallet_id, app_id, origin, secret, account_ref, permissions, days):
        if (not isinstance(account_ref, str) or not re.fullmatch('[a-f0-9]{32,64}', account_ref)
                or type(days) is not int or days not in (1, 7, 30)):
            raise Refused
        app = authenticate(db, app_id, secret, origin)
        requested = scopes(permissions, app['permissions'].split())
        check_wallet(db, owner, wallet_id)
        now = int(time.time())
        existing = db.execute(self.query + ' WHERE r.app_id=? AND (r.account_ref=? OR r.wallet_id=?)',
                              (app_id, account_ref, wallet_id))
        if any(status(row, now) in ('Active', 'Pending', 'Approved') for row in existing):
            raise Refused
        handle = secrets.token_hex(16)
        code = f'{secrets.randbelow(1000000):06d}'
        db.execute("""INSERT INTO acorn_connect.requests
            (id,issuer,app_id,account_ref,owner,wallet_id,permissions,code,days,created_at,version)
            VALUES(?,?,?,?,?,?,?,?,?,?,1)""",
            (handle, self.issuer, app_id, account_ref, owner, wallet_id, requested, code, days, now))
        return handle, code

    def overview(self, owner):
        with closing(self.store.connect()) as db:
            now = int(time.time())
            rows = db.execute(self.query + """ WHERE r.owner=? AND r.issuer=? AND EXISTS
                (SELECT 1 FROM wallets w WHERE w.owner=r.owner AND w.wallet_id=r.wallet_id
                 AND w.status='active') ORDER BY r.created_at DESC""", (binding_owner(db, owner), self.issuer))
            return [dict(row, status=status(row, now), expires=expiry(row)) for row in rows]

    def decide(self, owner, handle, action, permissions=()):
        with closing(self.store.connect()) as db, db:
            row = db.execute(self.query + ' WHERE r.id=? AND r.owner=? AND r.issuer=?',
                             (handle, owner, self.issuer)).fetchone()
            if not row:
                raise Refused
            check_wallet(db, owner, row['wallet_id'])
            now = int(time.time())
            state = status(row, now)
            if state in ('Active', 'Approved') and action == 'revoke' and not permissions:
                db.execute('INSERT INTO acorn_connect.revocations(id,revoked_at) VALUES(?,?)', (handle, now))
                return
            if state != 'Pending' or action not in ('approve', 'deny'):
                raise Refused
            allowed = ''
            if action == 'approve':
                allowed = scopes(permissions, set(row['permissions'].split()) & set(row['ceiling'].split()))
            db.execute("""INSERT INTO acorn_connect.decisions(id,approved,allowed,decided_at)
                          VALUES(?,?,?,?)""", (handle, action == 'approve', allowed, now))

    def _bound(self, db, app_id, origin, secret, account_ref, handle):
        authenticate(db, app_id, secret, origin)
        row = db.execute(self.query + ' WHERE r.id=? AND r.app_id=? AND r.account_ref=? AND r.issuer=?',
                         (handle, app_id, account_ref, self.issuer)).fetchone()
        if not row:
            raise Refused
        return row

    def disconnect(self, *, app_id, origin, secret, account_ref, handle):
        """A backend can surrender its own grant, including after a lost response."""
        with closing(self.store.connect()) as db, db:
            row = self._bound(db, app_id, origin, secret, account_ref, handle)
            if row['revoked_at'] is not None:
                return
            if not row['approved']:
                raise Refused
            db.execute('INSERT INTO acorn_connect.revocations(id,revoked_at) VALUES(?,?)',
                       (handle, int(time.time())))

    def authorize(self, *, app_id, origin, secret, account_ref, handle, permission):
        """One current decision, never a reusable capability or a record gateway."""
        with closing(self.store.connect()) as db, db:
            return self.authorized_target(db, app_id, origin, secret, account_ref, handle, permission)[1]

    def authorized_target(self, db, app_id, origin, secret, account_ref, handle, permission, *, paired=False):
        row = self._bound(db, app_id, origin, secret, account_ref, handle)
        if status(row, int(time.time())) != 'Active' or (paired and not row.get('pair_id')):
            raise Refused
        for field in ('permissions', 'ceiling', 'allowed'):
            scopes([permission], row[field].split())
        check_wallet(db, row['owner'], row['wallet_id'])
        return row['owner'], Collection(row['wallet_id'], app_id, account_ref)


def configured(wallets, issuer):
    if not wallets or not wallets.store.explicit_bindings or wallets.store.database.engine is None:
        return None
    try:
        with closing(wallets.store.connect()) as db:
            db.execute(QUERY + ' LIMIT 0')
            for table in ('applications', 'requests', 'decisions', 'revocations'):
                name = 'acorn_connect.' + table
                rights = db.execute("""SELECT has_table_privilege(?, 'INSERT') AS writable,
                    has_table_privilege(?, 'UPDATE,DELETE,TRUNCATE') AS mutable,
                    has_any_column_privilege(?, 'UPDATE') AS editable""", (name, name, name)).fetchone()
                if rights['mutable'] or rights['editable'] or rights['writable'] != (table != 'applications'):
                    return None
    except DATABASE_ERRORS:
        return None
    service = Connect(wallets.store, issuer)
    try:
        with closing(wallets.store.connect()) as db:
            if db.execute("SELECT to_regclass('acorn_connect.pairings') IS NOT NULL").fetchone()[0]:
                # Enforce receipt checks even when invitation routes are switched off.
                service.query = PAIR_QUERY
                db.execute(service.query + ' LIMIT 0')
                service.pairing = all(db.execute(
                    """SELECT has_table_privilege(?, 'INSERT') AND has_table_privilege(?, 'SELECT')
                        AND NOT has_table_privilege(?, 'UPDATE,DELETE,TRUNCATE')
                        AND NOT has_any_column_privilege(?, 'UPDATE')""",
                    (f'acorn_connect.{table}',) * 4).fetchone()[0]
                    for table in ('invitations', 'pairings', 'receipts'))
    except DATABASE_ERRORS:
        return None
    return service
