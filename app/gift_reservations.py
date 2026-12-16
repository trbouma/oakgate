"""Funding reservations share the ordinary custody transaction lock."""
from contextlib import closing

from app.database import PostgresConnection, StorageError, postgres_engine
from app.migrations import gifts, timed_gifts


def reserved(db, owner, *, except_operation=None):
    return db.execute("""SELECT 1 FROM bearer_provisions p
        JOIN gift_transfers t ON t.provision=p.id
        WHERE p.funder=? AND t.purpose='fund'
        AND t.state IN ('started','submitted','held') AND t.operation_id<>?
        LIMIT 1""", (owner, except_operation or '')).fetchone() is not None


READ_TABLES = {'alembic_version', 'wallets', 'wallet_bindings', 'outgoing_payments',
               'bearer_wallets', 'bearer_provisions', 'gift_lifecycle', 'gift_transfers'}
PROGRESS = {'state', 'encrypted_evidence', 'event_id', 'lease', 'lease_until', 'next_attempt'}


def _verify(conn):
    if conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() not in (gifts.REVISION, timed_gifts.REVISION):
        raise StorageError('Gift settlement schema required')
    if conn.exec_driver_sql("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication
            OR rolbypassrls OR has_schema_privilege(current_user,'public','CREATE')
            OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=pg_roles.oid)
            FROM pg_roles WHERE rolname=current_user""").scalar_one():
        raise StorageError('Dedicated gift worker required')
    tables = set()
    writable = set()
    for table, column, read, write, unsafe in conn.exec_driver_sql("""
            SELECT c.relname,a.attname,has_column_privilege(c.oid,a.attnum,'SELECT'),
                has_column_privilege(c.oid,a.attnum,'UPDATE'),
                has_column_privilege(c.oid,a.attnum,'INSERT,REFERENCES')
                OR has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER')
                OR pg_has_role(c.relowner,'USAGE')
            FROM pg_class c JOIN pg_attribute a ON c.oid=a.attrelid
            WHERE c.relnamespace='public'::regnamespace AND c.relkind IN ('r','p')
                AND a.attnum>0 AND NOT a.attisdropped"""):
        if unsafe or read != (table in READ_TABLES) or (write and table != 'gift_transfers'):
            raise StorageError('Unexpected funding worker permissions')
        if read:
            tables.add(table)
        if write:
            writable.add(column)
    if tables != READ_TABLES or writable != PROGRESS:
        raise StorageError('Incorrect funding worker grants')


class FundingWriter:
    """Separate maintenance connection. Never replace the application engine."""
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
                _verify(conn)
        except Exception:
            self.close()
            raise

    def close(self):
        self.engine.dispose()


def connection(service, writer):
    store = service.store
    if not store.database.has_gift_storage:
        raise StorageError('Gift storage unavailable')
    if store.database.engine is None and writer is None:
        return closing(store.connect())
    if not isinstance(writer, FundingWriter) or writer.store is not store:
        raise StorageError('Dedicated funding writer required')
    return closing(PostgresConnection(writer.engine.connect()))
