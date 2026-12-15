"""Revision 0002. No custody service, decryption, or account discovery."""
import re

from app.db_diagnostics import SchemaValidationError

REVISION = '0002_wallet_bindings'
DDL = """CREATE TABLE wallet_bindings (
    account_key TEXT NOT NULL PRIMARY KEY,
    owner TEXT NOT NULL UNIQUE REFERENCES wallets(owner),
    CHECK (account_key = owner)
)"""


def validate_owners(rows):
    """Validate legacy shape. The operator must independently confirm provenance."""
    counts = {'active': 0, 'pending': 0}
    for owner, status in rows:
        if (not isinstance(owner, str) or not re.fullmatch('[0-9a-f]{64}', owner)
                or status not in counts):
            raise SchemaValidationError('Unexpected legacy owner or wallet state. Review provenance offline.')
        counts[status] += 1
    return counts


def check_coverage(execute):
    missing = execute("""SELECT count(*) FROM wallets w LEFT JOIN wallet_bindings b
        ON b.owner=w.owner AND b.account_key=w.owner WHERE b.owner IS NULL""").fetchone()[0]
    extra = execute("""SELECT count(*) FROM wallet_bindings b LEFT JOIN wallets w
        ON b.owner=w.owner WHERE w.owner IS NULL OR b.account_key<>b.owner""").fetchone()[0]
    if missing or extra:
        raise SchemaValidationError('Wallet binding mismatch. Stop and investigate without automatic repair.')
    return execute('SELECT count(*) FROM wallet_bindings').fetchone()[0]


def upgrade_verified(connection):
    execute = connection.exec_driver_sql
    validate_owners(execute('SELECT owner,status FROM wallets'))
    execute(DDL)
    execute('INSERT INTO wallet_bindings(account_key,owner) SELECT owner,owner FROM wallets')
    check_coverage(execute)
