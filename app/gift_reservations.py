"""Funding reservations share the ordinary custody transaction lock."""
from contextlib import closing
from hashlib import sha256

from app.database import PostgresConnection, StorageError, postgres_engine
from app.migrations import gifts, timed_gifts


def credit_prefix(owner):
    return 'credit:' + sha256(owner.encode()).hexdigest() + ':'


def credit_pending(db, owner):
    return db.execute("""SELECT 1 FROM gift_reservations WHERE outcome IS NULL
        AND payment_id LIKE ? LIMIT 1""", (credit_prefix(owner) + '%',)).fetchone() is not None


def reserved(db, owner, *, except_operation=None):
    return db.execute("""SELECT 1 FROM bearer_provisions p
        JOIN gift_transfers t ON t.provision=p.id
        WHERE p.funder=? AND t.purpose='fund'
        AND t.state IN ('started','submitted','held') AND t.operation_id<>?
        LIMIT 1""", (owner, except_operation or '')).fetchone() is not None


READ_TABLES = {'alembic_version', 'wallets', 'wallet_bindings', 'outgoing_payments',
               'bearer_wallets', 'bearer_provisions', 'gift_lifecycle', 'gift_transfers'}
PROGRESS = {'state', 'encrypted_evidence', 'event_id', 'lease', 'lease_until', 'next_attempt'}


APPROVAL_INSERT = {
    'gift_lifecycle': set('provision origin_wallet encrypted_approval generation return_days approved_at'.split()),
    'gift_transfers': set('operation_id asset input_keyset net fee fee_limit provision purpose state encrypted_intent'.split()),
}


def _verify(conn, *, approval=False, checkout=False):
    if conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() not in (gifts.REVISION, timed_gifts.REVISION):
        raise StorageError('Gift settlement schema required')
    if conn.exec_driver_sql("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication
            OR rolbypassrls OR has_schema_privilege(current_user,'public','CREATE')
            OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid)
            FROM pg_roles WHERE rolname=current_user""").scalar_one():
        raise StorageError('Dedicated gift worker required')
    expected = READ_TABLES
    if approval or checkout:
        expected = (READ_TABLES - {'outgoing_payments'}) | {'issuance'}
        if not conn.exec_driver_sql("SELECT has_schema_privilege(current_user,'gift_nfc','USAGE')").scalar_one():
            raise StorageError('Gift card read access required')
        if conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() != timed_gifts.REVISION:
            raise StorageError('Timed gift storage required')
    inserts = APPROVAL_INSERT if approval else {}
    updates = {'gift_lifecycle': {'activated_at', 'deadline'}} if approval else {'gift_transfers': PROGRESS}
    if checkout:
        expected |= {'gift_reservations', 'pos_terminals'}
        inserts = {'gift_reservations': {'payment_id', 'provision', 'reserved_at', 'encrypted_intent'}}
        updates = {'gift_lifecycle': {'accepted_at'},
                   'gift_reservations': {'outcome', 'resolved_at', 'encrypted_intent'}}
    tables = set()
    inserted = set()
    writable = set()
    for table, column, read, write, insert, unsafe in conn.exec_driver_sql("""
            SELECT c.relname,a.attname,has_column_privilege(c.oid,a.attnum,'SELECT'),
                has_column_privilege(c.oid,a.attnum,'UPDATE'),
                has_column_privilege(c.oid,a.attnum,'INSERT'),
                has_column_privilege(c.oid,a.attnum,'REFERENCES')
                OR has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER')
                OR pg_has_role(c.relowner,'USAGE')
            FROM pg_class c JOIN pg_attribute a ON c.oid=a.attrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE (n.nspname='public' OR (n.nspname='gift_nfc' AND c.relname='issuance'))
                AND c.relkind IN ('r','p')
                AND a.attnum>0 AND NOT a.attisdropped"""):
        if insert:
            inserted.add((table, column))
        if unsafe or read != (table in expected):
            raise StorageError('Unexpected funding worker permissions')
        if read:
            tables.add(table)
        if write:
            writable.add((table, column))
    if (tables != expected or inserted != {(t, c) for t, cols in inserts.items() for c in cols}
            or writable != {(t, c) for t, cols in updates.items() for c in cols}):
        raise StorageError('Incorrect funding worker grants')


class _Writer:
    """Separate maintenance connection. Never replace the application engine."""
    checkout = False

    def __init__(self, store, url):
        runtime = store.database.engine
        if not runtime or not store.database.has_gift_storage or not store.explicit_bindings:
            raise StorageError('Explicit PostgreSQL gift storage required')
        self.store = store
        self.engine = postgres_engine(url)
        target = self.engine.url
        if (not target.username or target.username == runtime.url.username
                or target.set(username=runtime.url.username, password=runtime.url.password) != runtime.url):
            self.engine.dispose()
            raise StorageError('Use a separate role on the same database')
        try:
            with self.engine.connect() as conn:
                _verify(conn, approval=self.approval, checkout=self.checkout)
        except Exception:
            self.close()
            raise

    def close(self):
        self.engine.dispose()


class CheckoutWriter(_Writer):
    approval = False
    checkout = True

    def connect(self):
        return PostgresConnection(self.engine.connect())


class FundingWriter(_Writer):
    approval = False


class ApprovalWriter(_Writer):
    approval = True

    def connect(self):
        return PostgresConnection(self.engine.connect())


def connection(service, writer):
    store = service.store
    if not store.database.has_gift_storage:
        raise StorageError('Gift storage unavailable')
    if store.database.engine is None and writer is None:
        return closing(store.connect())
    if not isinstance(writer, FundingWriter) or writer.store is not store:
        raise StorageError('Dedicated funding writer required')
    return closing(PostgresConnection(writer.engine.connect()))
