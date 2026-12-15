"""Add empty lifecycle, reservation and transfer tables."""
from alembic import op
from app.migrations import gifts

revision = '0005_gift_settlement'
down_revision = '0004_wallet_provisioning'
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().config.attributes.get('verified_gift_upgrade'):
        raise RuntimeError('Use the offline upgrade-gifts command')
    gifts.upgrade_verified(op.get_bind())


def downgrade():
    raise RuntimeError('Restore a verified backup before resuming writers')
