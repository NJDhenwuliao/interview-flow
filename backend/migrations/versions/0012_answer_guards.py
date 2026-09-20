"""Bind answer provenance to the exact question and restrict task transitions."""
from alembic import op

revision = "0012_answer_guards"
down_revision = "0011_reference_answers"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.answer_generation_jobs ADD UNIQUE(workspace_id,id,question_id,question_version_id)""")
    op.execute("""ALTER TABLE app.answer_versions ADD FOREIGN KEY
      (workspace_id,generation_job_id,question_id,question_version_id)
      REFERENCES app.answer_generation_jobs(workspace_id,id,question_id,question_version_id),
      ADD CHECK(generation_job_id IS NULL OR question_workspace_id=workspace_id)""")
    op.execute("""CREATE FUNCTION app.guard_answer_task_transition() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$ BEGIN
        IF current_user='interviewflow_app' THEN
          IF NEW.status<>'cancelled' OR OLD.status NOT IN ('queued','running','cancelled')
            THEN RAISE EXCEPTION 'Only task cancellation is allowed to the API role'; END IF;
        END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.guard_answer_task_transition() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_answer_task_transition BEFORE UPDATE ON app.answer_generation_jobs
      FOR EACH ROW EXECUTE FUNCTION app.guard_answer_task_transition()""")
    op.execute("""CREATE FUNCTION app.guard_answer_manifest() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$ BEGIN
        IF NOT EXISTS(SELECT 1 FROM app.documents d JOIN app.document_versions v ON v.document_id=d.id
          AND v.workspace_id=d.workspace_id WHERE d.id=NEW.document_id AND v.id=NEW.document_version_id
          AND d.workspace_id=NEW.workspace_id AND d.document_kind='technical_reference'
          AND d.deleted_at IS NULL AND d.license_state<>'revoked' AND v.content_status='available')
          THEN RAISE EXCEPTION 'Only available technical references can enter an answer manifest'; END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.guard_answer_manifest() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_answer_manifest BEFORE INSERT ON app.answer_job_sources
      FOR EACH ROW EXECUTE FUNCTION app.guard_answer_manifest()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
