"""Select the exact schema contract for an existing SQLite database."""
from app.migrations import baseline, bearer, gifts, provisioning, wallet_bindings

BINDINGS = [*baseline.OBJECTS, {
    'name': 'wallet_bindings', 'table': 'wallet_bindings',
    'type': 'table', 'sql': wallet_bindings.DDL,
}]


BEARER = BINDINGS + [
    {'name': table.name, 'table': table.name, 'type': 'table', 'sql': bearer.sqlite_ddl(table)}
    for table in bearer.TABLES
]


PROVISIONING = BEARER + [{
    'name': provisioning.drafts.name, 'table': provisioning.drafts.name,
    'type': 'table', 'sql': bearer.sqlite_ddl(provisioning.drafts),
}]


def gift_inventory():
    from sqlalchemy.dialects import sqlite
    from sqlalchemy.schema import CreateIndex
    for table in gifts.TABLES:
        yield dict(name=table.name, table=table.name, type='table', sql=bearer.sqlite_ddl(table))
        for index in table.indexes:
            yield dict(name=index.name, table=table.name, type='index',
                       sql=str(CreateIndex(index).compile(dialect=sqlite.dialect())))


GIFTS = PROVISIONING + list(gift_inventory())


def version(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='alembic_version'").fetchone():
        return None
    rows = list(db.execute('SELECT version_num FROM alembic_version'))
    if not rows:
        return None
    if len(rows) != 1 or rows[0][0] not in (baseline.REVISION, wallet_bindings.REVISION, bearer.REVISION, provisioning.REVISION, gifts.REVISION):
        raise baseline.SchemaMismatch('Unsupported SQLite revision')
    return rows[0][0]


def validate(db):
    if version(db) == gifts.REVISION:
        return baseline.validate_schema(db, GIFTS, gifts.REVISION)
    if version(db) == provisioning.REVISION:
        return baseline.validate_schema(db, PROVISIONING, provisioning.REVISION)
    if version(db) == bearer.REVISION:
        return baseline.validate_schema(db, BEARER, bearer.REVISION)
    if version(db) == wallet_bindings.REVISION:
        return baseline.validate_schema(db, BINDINGS, wallet_bindings.REVISION)
    return baseline.validate(db)
