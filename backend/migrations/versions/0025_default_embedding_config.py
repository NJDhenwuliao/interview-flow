"""Allow one default embedding configuration per personal workspace."""
from alembic import op

revision = "0025_default_embedding_config"
down_revision = "0024_study_stream_progress"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.embedding_configs ADD COLUMN is_default boolean NOT NULL DEFAULT false,
      ADD CHECK(NOT is_default OR enabled);
      CREATE UNIQUE INDEX uq_default_embedding_config
        ON app.embedding_configs(workspace_id,owner_user_id)
        WHERE is_default AND deleted_at IS NULL;
      GRANT UPDATE(is_default) ON app.embedding_configs TO interviewflow_app""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
