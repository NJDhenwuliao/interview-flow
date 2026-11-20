"""Isolated voice runtime, scoped leases and delivery-aware interview projection."""
from pathlib import Path
from alembic import op

revision = '0039_realtime_voice'
down_revision = '0038_mock_learning_stream'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')
