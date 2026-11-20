"""Reconcile expired mock jobs and allow bounded retries after response-contract upgrades."""
from pathlib import Path
from alembic import op

revision = '0037_mock_recovery'
down_revision = '0036_memory_context_guards'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')
