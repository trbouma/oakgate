"""0005. Empty gift lifecycle and settlement storage. Never backfill existing wallets."""
from sqlalchemy import (BigInteger, CheckConstraint, Column, ForeignKey, Index,
                        LargeBinary, MetaData, Table, Text, UniqueConstraint, text)

from app.migrations import bearer, provisioning

REVISION = '0005_gift_settlement'
schema = MetaData()
for original in provisioning.schema.tables.values():
    original.to_metadata(schema)


def integer(name, *, nullable=False):
    return Column(name, BigInteger, nullable=nullable)


# The original wallet ID survives changes to the funder's authentication.
# The disposition is a single slot on this row, never two competing jobs.
gifts = Table('gift_lifecycle', schema,
    Column('provision', Text, ForeignKey('bearer_provisions.id'), primary_key=True),
    Column('origin_wallet', Text, ForeignKey('wallets.wallet_id'), nullable=False),
    Column('encrypted_approval', LargeBinary, nullable=False),
    integer('generation'), integer('approved_at'), integer('return_days'),
    integer('activated_at', nullable=True), integer('deadline', nullable=True),
    integer('accepted_at', nullable=True),
    Column('disposition', Text),
    Column('destination_wallet', Text, ForeignKey('wallets.wallet_id')),
    integer('revoked_at', nullable=True), integer('retired_at', nullable=True),
    Column('encrypted_closure', LargeBinary),
    CheckConstraint('length(encrypted_approval) > 0 AND generation > 0 AND approved_at > 0'),
    CheckConstraint('return_days IN (0,7,30,90)'),
    CheckConstraint('activated_at IS NULL OR activated_at >= approved_at'),
    CheckConstraint('((activated_at IS NULL OR return_days = 0) AND deadline IS NULL) OR '
                    '(activated_at IS NOT NULL AND return_days > 0 AND deadline IS NOT NULL '
                    'AND deadline = activated_at + return_days * 86400)'),
    CheckConstraint('accepted_at IS NULL OR (activated_at IS NOT NULL AND accepted_at >= activated_at)'),
    CheckConstraint('(disposition IS NULL AND destination_wallet IS NULL AND revoked_at IS NULL) OR '
                    '(disposition IS NOT NULL AND destination_wallet IS NOT NULL AND revoked_at IS NOT NULL '
                    'AND activated_at IS NOT NULL AND revoked_at >= activated_at AND '
                    "((disposition = 'redeem' AND accepted_at IS NOT NULL AND accepted_at <= revoked_at) OR "
                    "(disposition = 'return' AND destination_wallet = origin_wallet AND accepted_at IS NULL "
                    'AND deadline IS NOT NULL AND revoked_at >= deadline)))'),
    CheckConstraint('(retired_at IS NULL AND encrypted_closure IS NULL) OR '
                    '(retired_at IS NOT NULL AND revoked_at IS NOT NULL AND retired_at >= revoked_at '
                    'AND encrypted_closure IS NOT NULL AND length(encrypted_closure) > 0)'))
Index('gift_deadlines', gifts.c.deadline, gifts.c.provision)


def gift_ref():
    return Column('provision', Text, ForeignKey('gift_lifecycle.provision'), nullable=False)


reservations = Table('gift_reservations', schema,
    Column('payment_id', Text, primary_key=True), gift_ref(),
    integer('reserved_at'), integer('resolved_at', nullable=True),
    Column('outcome', Text), Column('encrypted_intent', LargeBinary, nullable=False),
    CheckConstraint('length(payment_id) > 0 AND reserved_at > 0 AND length(encrypted_intent) > 0'),
    CheckConstraint('(resolved_at IS NULL AND outcome IS NULL) OR '
                    '(resolved_at IS NOT NULL AND resolved_at >= reserved_at AND outcome IS NOT NULL '
                    "AND outcome IN ('paid','failed'))"))
pending = text('resolved_at IS NULL')
Index('gift_open_reservation', reservations.c.provision, unique=True,
      sqlite_where=pending, postgresql_where=pending)

# One immutable operation reference per direction, asset and input keyset.
# Acorn retains the separate encrypted swap journal and bearer material.
transfers = Table('gift_transfers', schema,
    Column('operation_id', Text, primary_key=True), gift_ref(),
    Column('purpose', Text, nullable=False), Column('asset', Text, nullable=False),
    Column('input_keyset', Text, nullable=False),
    integer('net'), integer('fee'), integer('fee_limit'),
    Column('encrypted_intent', LargeBinary, nullable=False),
    Column('state', Text, nullable=False), Column('event_id', Text, unique=True),
    Column('encrypted_evidence', LargeBinary),
    integer('next_attempt', nullable=True), Column('lease', Text),
    integer('lease_until', nullable=True),
    UniqueConstraint('provision', 'purpose', 'asset', 'input_keyset'),
    CheckConstraint("purpose IN ('fund','redeem','return')"),
    CheckConstraint('length(operation_id) > 0 AND length(asset) > 0 AND length(input_keyset) > 0'),
    CheckConstraint('net > 0 AND fee >= 0 AND fee_limit >= fee AND length(encrypted_intent) > 0'),
    CheckConstraint("state IN ('approved','started','submitted','held','confirmed')"),
    CheckConstraint("(state <> 'submitted' AND state <> 'confirmed') OR (event_id IS NOT NULL AND length(event_id) > 0)"),
    CheckConstraint("state <> 'confirmed' OR (encrypted_evidence IS NOT NULL AND length(encrypted_evidence) > 0 "
                    'AND lease IS NULL AND next_attempt IS NULL)'),
    CheckConstraint('(lease IS NULL AND lease_until IS NULL) OR (lease IS NOT NULL AND length(lease) > 0 '
                    'AND lease_until IS NOT NULL AND lease_until > 0)'))
Index('gift_due_transfers', transfers.c.next_attempt, transfers.c.operation_id)

TABLES = (gifts, reservations, transfers)
for table in TABLES:
    for column in table.columns:
        if isinstance(column.type, BigInteger):
            table.append_constraint(CheckConstraint(
                f"{column.name} IS NULL OR typeof({column.name}) = 'integer'",
                info={'sqlite_only': True}).ddl_if(dialect='sqlite'))


def upgrade_verified(connection):
    bearer.check_storage(connection.exec_driver_sql)
    for table in TABLES:
        table.create(connection)
