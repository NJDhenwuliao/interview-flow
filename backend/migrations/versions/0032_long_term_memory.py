"""Evidence-backed private memory, personalization bundles and leased coaching jobs."""
from pathlib import Path
from alembic import op

revision = "0032_long_term_memory"
down_revision = "0031_resume_asset_retention"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix('.sql').read_text(encoding='utf-8'))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration.')
