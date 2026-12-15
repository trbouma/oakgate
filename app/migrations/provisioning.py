"""0004. Wallet-initiated, unfunded preparation precedes card issuance."""
from sqlalchemy import BigInteger, CheckConstraint, Column, ForeignKey, LargeBinary, MetaData, Table, Text, UniqueConstraint

from app.migrations import bearer

REVISION = '0004_wallet_provisioning'
schema = MetaData()
for original in bearer.schema.tables.values():
    original.to_metadata(schema)

# No terminal, card or transfer exists yet. The encrypted plan is not approval.
drafts = Table('bearer_provisions', schema,
    Column('id', Text, primary_key=True),
    Column('owner', Text, ForeignKey('bearer_wallets.owner'), nullable=False, unique=True),
    Column('funder', Text, ForeignKey('wallet_bindings.account_key'), nullable=False),
    Column('request_key', Text, nullable=False),
    Column('encrypted_plan', LargeBinary, nullable=False),
    Column('created_at', BigInteger, nullable=False),
    Column('initialized_at', BigInteger),
    UniqueConstraint('funder', 'request_key'),
    CheckConstraint('length(id) > 0 AND length(request_key) > 0'),
    CheckConstraint('created_at > 0'),
    CheckConstraint('initialized_at IS NULL OR initialized_at >= created_at'))


def upgrade_verified(connection):
    bearer.check_storage(connection.exec_driver_sql)
    drafts.create(connection)
