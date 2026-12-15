"""Add wallet preparation requests without modifying 0003 data."""
from alembic import op
from app.migrations import provisioning

revision = '0004_wallet_provisioning'
down_revision = '0003_bearer_storage'
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().config.attributes.get('verified_provisioning_upgrade'):
        raise RuntimeError('Use the offline upgrade-provisioning command')
    provisioning.upgrade_verified(op.get_bind())


def downgrade():
    raise RuntimeError('Restore a verified backup before resuming writers')
