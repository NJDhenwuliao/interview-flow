"""Enforce fixed-preview provenance independently of the Python service."""
from alembic import op

revision = "0015_retrieval_guards"
down_revision = "0014_retrieval_previews"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION app.guard_fixed_answer() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$ BEGIN
        IF NEW.retrieval_preview_id IS NOT NULL AND NOT EXISTS(
          SELECT 1 FROM app.retrieval_previews p WHERE p.id=NEW.retrieval_preview_id
            AND p.workspace_id=NEW.workspace_id AND p.owner_user_id=NEW.owner_user_id
            AND p.question_id=NEW.question_id AND p.question_version_id=NEW.question_version_id
            AND p.status='ready' AND p.expires_at>clock_timestamp() AND p.preview_hash=NEW.preview_hash
            AND p.retrieval_version=NEW.retrieval_version AND app.preview_visible(p.id)
            AND EXISTS(SELECT 1 FROM app.retrieval_preview_evidence e WHERE e.preview_id=p.id))
          THEN RAISE EXCEPTION 'Invalid fixed preview'; END IF;
        RETURN NEW;
      END $$""")
    op.execute("""CREATE FUNCTION app.guard_fixed_answer_manifest() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$
      DECLARE pid uuid; BEGIN
        SELECT retrieval_preview_id INTO pid FROM app.answer_generation_jobs WHERE id=NEW.job_id;
        IF pid IS NULL THEN RETURN NEW; END IF;
        IF TG_TABLE_NAME='answer_job_sources' THEN
          IF NOT EXISTS(SELECT 1 FROM app.retrieval_preview_sources s WHERE s.preview_id=pid
            AND s.document_id=NEW.document_id AND s.document_version_id=NEW.document_version_id)
            THEN RAISE EXCEPTION 'Source not in fixed preview'; END IF;
        ELSE
          IF NOT EXISTS(SELECT 1 FROM app.retrieval_preview_evidence e WHERE e.preview_id=pid
            AND e.chunk_id=NEW.chunk_id AND e.document_version_id=NEW.document_version_id
            AND e.content_hash=NEW.content_hash AND e.label=NEW.label AND e.ordinal=NEW.ordinal AND e.score=NEW.score)
            THEN RAISE EXCEPTION 'Evidence not in fixed preview'; END IF;
        END IF;
        RETURN NEW;
      END $$""")
    op.execute("""CREATE FUNCTION app.guard_preview_source_index() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$ BEGIN
        IF NEW.index_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM app.retrieval_indexes i
          JOIN app.retrieval_previews p ON p.id=NEW.preview_id AND p.embedding_space_id=i.embedding_space_id
          WHERE i.id=NEW.index_id AND i.workspace_id=NEW.workspace_id AND i.document_id=NEW.document_id
            AND i.document_version_id=NEW.document_version_id AND i.state='active')
          THEN RAISE EXCEPTION 'Index does not match the preview source'; END IF;
        RETURN NEW;
      END $$""")
    for name in ("guard_fixed_answer", "guard_fixed_answer_manifest", "guard_preview_source_index"):
        op.execute(f"REVOKE ALL ON FUNCTION app.{name}() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_fixed_answer BEFORE INSERT ON app.answer_generation_jobs
      FOR EACH ROW EXECUTE FUNCTION app.guard_fixed_answer()""")
    for table in ("answer_job_sources", "answer_job_evidence"):
        op.execute(f"""CREATE TRIGGER guard_fixed_answer_manifest BEFORE INSERT ON app.{table}
          FOR EACH ROW EXECUTE FUNCTION app.guard_fixed_answer_manifest()""")
    op.execute("""CREATE TRIGGER guard_preview_source_index BEFORE INSERT ON app.retrieval_preview_sources
      FOR EACH ROW EXECUTE FUNCTION app.guard_preview_source_index()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
