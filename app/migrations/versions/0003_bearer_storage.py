"""Add empty bearer storage to a verified 0002 database."""
from alembic import op
from app.migrations import bearer

revision = '0003_bearer_storage'
down_revision = '0002_wallet_bindings'
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().config.attributes.get('verified_bearer_upgrade'):
        raise RuntimeError('Use the offline upgrade-bearer command')
    bearer.upgrade_verified(op.get_bind())


def downgrade():
    raise RuntimeError('Restore the verified pre-upgrade backup before resuming writers')
