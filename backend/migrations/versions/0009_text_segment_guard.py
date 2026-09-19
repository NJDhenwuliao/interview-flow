"""Avoid planning image-table queries on the text-only trigger path."""
from alembic import op

revision = "0009_text_segment_guard"
down_revision = "0008_question_library"
branch_labels = None
depends_on = None


def upgrade():
    # SQL boolean expressions do not provide a safe privilege/plan boundary.
    # Use a procedural branch so cached generic plans for text batches cannot
    # require image-table privileges that the text-only runtime intentionally lacks.
    op.execute("""CREATE OR REPLACE FUNCTION app.check_segment_source() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$
      DECLARE source_text text;
      BEGIN
        IF NEW.asset_id IS NOT NULL THEN
          IF NOT EXISTS(SELECT 1 FROM app.document_asset_links
            WHERE workspace_id=NEW.workspace_id AND document_version_id=NEW.document_version_id
              AND asset_id=NEW.asset_id) THEN
            RAISE EXCEPTION 'Asset is not attached to this document version' USING ERRCODE='23514';
          END IF;
        END IF;
        IF NEW.char_start IS NOT NULL THEN
          SELECT raw_text INTO source_text FROM app.document_versions
            WHERE workspace_id=NEW.workspace_id AND id=NEW.document_version_id;
          IF source_text IS NULL OR NEW.char_end>char_length(source_text) THEN
            RAISE EXCEPTION 'Segment character range exceeds source' USING ERRCODE='23514';
          END IF;
        END IF;
        RETURN NEW;
      END $$""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
