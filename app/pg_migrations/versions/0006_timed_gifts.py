"""Permit time-limited partial returns without changing legacy approvals."""
from alembic import op
from app.migrations import timed_gifts

revision = timed_gifts.REVISION
down_revision = '0005_gift_settlement'
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().config.attributes.get('verified_timed_upgrade'):
        raise RuntimeError('Use the offline upgrade-timed-gifts command')
    timed_gifts.upgrade_verified(op.get_bind())


def downgrade():
    raise RuntimeError('Restore a verified backup before resuming writers')
