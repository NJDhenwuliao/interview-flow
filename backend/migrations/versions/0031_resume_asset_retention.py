"""Keep resume-linked images out of the unclaimed-upload cleanup path."""
from alembic import op
from sqlalchemy import text

revision = '0031_resume_asset_retention'
down_revision = '0030_personal_profile'
branch_labels = None
depends_on = None


def upgrade():
    definition = op.get_bind().execute(text("SELECT pg_get_functiondef('app.image_cleanup_batch()'::regprocedure)")).scalar_one()
    old = 'AND NOT EXISTS(SELECT 1 FROM app.image_import_items i WHERE i.asset_id=a.id)'
    if definition.count(old) != 1:
        raise RuntimeError('Unexpected prior image cleanup function')
    op.execute(definition.replace(old,old+'\n          AND NOT EXISTS(SELECT 1 FROM app.resume_images ri WHERE ri.asset_id=a.id)'))


def downgrade():
    raise RuntimeError('Use a reviewed forward migration; destructive downgrade disabled.')
