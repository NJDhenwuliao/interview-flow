"""Independent adaptive mock interviews, durable messages and progressive reviews."""
from pathlib import Path
from alembic import op

revision = '0033_dynamic_mock_interviews'
down_revision = '0032_long_term_memory'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')
