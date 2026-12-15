"""Select the exact schema contract for an existing SQLite database."""
from app.migrations import baseline, wallet_bindings

BINDINGS = [*baseline.OBJECTS, {
    'name': 'wallet_bindings', 'table': 'wallet_bindings',
    'type': 'table', 'sql': wallet_bindings.DDL,
}]


def version(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='alembic_version'").fetchone():
        return None
    rows = list(db.execute('SELECT version_num FROM alembic_version'))
    if not rows:
        return None
    if len(rows) != 1 or rows[0][0] not in (baseline.REVISION, wallet_bindings.REVISION):
        raise baseline.SchemaMismatch('Unsupported SQLite revision')
    return rows[0][0]


def validate(db):
    if version(db) == wallet_bindings.REVISION:
        return baseline.validate_schema(db, BINDINGS, wallet_bindings.REVISION)
    return baseline.validate(db)
