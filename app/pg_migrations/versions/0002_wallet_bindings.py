"""Mirror existing account keys without rewriting wallet data."""
from alembic import op
from app.migrations.wallet_bindings import upgrade_verified

revision = '0002_wallet_bindings'
down_revision = '0001_postgres_schema'
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().config.attributes.get('verified_binding_upgrade'):
        raise RuntimeError('Use the offline upgrade-bindings command')
    upgrade_verified(op.get_bind())


def downgrade():
    raise RuntimeError('Restore the verified pre-upgrade backup before resuming writers')
