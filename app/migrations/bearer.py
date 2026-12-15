"""Frozen 0003 storage contract. No issuance, custody decryption or backfill."""
import re

from sqlalchemy import (BigInteger, CheckConstraint, Column, ForeignKey, LargeBinary,
                        MetaData, Table, Text, UniqueConstraint)
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateTable

from app.db_diagnostics import SchemaValidationError
from app.migrations import wallet_bindings
from app.postgres_schema import with_bindings

REVISION = '0003_bearer_storage'
schema = MetaData()
for original in with_bindings.tables.values():
    original.to_metadata(schema)

# Custody remains in wallets. A marker is never a login grant.
wallets = Table('bearer_wallets', schema,
    Column('owner', Text, ForeignKey('wallets.owner'), primary_key=True),
    Column('created_at', BigInteger, nullable=False),
    CheckConstraint("length(owner) = 71 AND substr(owner, 1, 7) = 'bearer:'"),
    CheckConstraint('created_at > 0'))

issuances = Table('bearer_issuances', schema,
    Column('id', Text, primary_key=True),
    Column('owner', Text, ForeignKey('bearer_wallets.owner'), nullable=False, unique=True),
    Column('funder', Text, ForeignKey('wallet_bindings.account_key'), nullable=False),
    Column('request_key', Text, nullable=False),
    Column('terminal', Text, ForeignKey('pos_terminals.id'), nullable=False),
    Column('card_id', Text, ForeignKey('nfc_cards.id'), unique=True),
    Column('state', Text, nullable=False),
    Column('created_at', BigInteger, nullable=False),
    Column('expires_at', BigInteger, nullable=False),
    UniqueConstraint('funder', 'request_key'),
    CheckConstraint('length(id) > 0 AND length(request_key) > 0'),
    CheckConstraint('created_at > 0 AND expires_at > created_at'),
    CheckConstraint("state IN ('pending','prepared','verified','funding','held','active','cancelled')"))

funding = Table('bearer_funding', schema,
    Column('issuance', Text, ForeignKey('bearer_issuances.id'), primary_key=True),
    Column('asset', Text, primary_key=True),
    Column('operation_id', Text, nullable=False, unique=True),
    Column('amount', BigInteger, nullable=False),
    Column('fee_limit', BigInteger, nullable=False),
    Column('state', Text, nullable=False),
    Column('encrypted_evidence', LargeBinary),
    CheckConstraint('length(asset) > 0 AND length(operation_id) > 0'),
    CheckConstraint('amount > 0 AND fee_limit >= 0'),
    CheckConstraint("typeof(amount) = 'integer' AND typeof(fee_limit) = 'integer'",
                    info={'sqlite_only': True}).ddl_if(dialect='sqlite'),
    CheckConstraint("state IN ('approved','submitted','held','received','cancelled')"),
    CheckConstraint("state <> 'received' OR encrypted_evidence IS NOT NULL"))

TABLES = (wallets, issuances, funding)


def sqlite_ddl(table):
    return str(CreateTable(table).compile(dialect=sqlite.dialect())).strip()


def check_storage(execute):
    """Reject broken personal links, overlapping authority and premature activation."""
    counts = {'personal': 0, 'bearer': 0}
    rows = execute("""SELECT w.owner,w.status,b.account_key,m.owner
        FROM wallets w LEFT JOIN wallet_bindings b ON b.owner=w.owner
        LEFT JOIN bearer_wallets m ON m.owner=w.owner""")
    for row in rows:
        # The PostgreSQL runtime adapter iterates mapping keys, unlike raw SQL rows.
        owner, status, account, marker = (row[i] for i in range(4))
        if (marker is None and account == owner and isinstance(owner, str)
                and re.fullmatch('[0-9a-f]{64}', owner) and status in ('active', 'pending')):
            counts['personal'] += 1
        elif (marker is not None and account is None and status == 'pending'
              and isinstance(owner, str) and re.fullmatch('bearer:[0-9a-f]{64}', owner)):
            counts['bearer'] += 1
        else:
            raise SchemaValidationError('Invalid wallet classification or binding. Stop and investigate.')
    for table in ('wallet_bindings', 'bearer_wallets'):
        if execute(f'''SELECT 1 FROM {table} t LEFT JOIN wallets w ON w.owner=t.owner
                       WHERE w.owner IS NULL LIMIT 1''').fetchone() is not None:
            raise SchemaValidationError('Orphaned wallet reference. Stop and investigate.')
    return counts


def upgrade_verified(connection):
    execute = connection.exec_driver_sql
    wallet_bindings.validate_owners(execute('SELECT owner,status FROM wallets'))
    wallet_bindings.check_coverage(execute)
    for table in TABLES:
        table.create(connection)
    check_storage(execute)
