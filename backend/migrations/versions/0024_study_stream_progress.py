"""Persist bounded, validated study-assistant streaming progress."""
from alembic import op

revision = "0024_study_stream_progress"
down_revision = "0023_openai_ocr"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE app.study_jobs ADD COLUMN partial_output text
      CHECK(partial_output IS NULL OR length(partial_output)<=10000)""")
    op.execute("""CREATE FUNCTION app.study_progress(p_id uuid,p_lease uuid,p_output text)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,app AS $$
      BEGIN
        IF p_output IS NULL OR length(p_output)>10000 THEN RETURN false; END IF;
        UPDATE app.study_jobs SET partial_output=p_output
          WHERE id=p_id AND status='running' AND lease_token=p_lease AND lease_until>now();
        RETURN FOUND;
      END $$;
      REVOKE ALL ON FUNCTION app.study_progress(uuid,uuid,text) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION app.study_progress(uuid,uuid,text) TO interviewflow_worker""")
    op.execute("ALTER FUNCTION app.study_progress(uuid,uuid,text) OWNER TO interviewflow_auth_executor")
    op.execute("""CREATE FUNCTION app.study_progress_read(p_id uuid) RETURNS jsonb
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE meta jsonb; output text;
      BEGIN
        meta:=app.study_job_meta(p_id);
        SELECT partial_output INTO output FROM app.study_jobs
          WHERE id=p_id AND workspace_id=app.request_workspace_id()
            AND owner_user_id=app.request_user_id()
            AND meta->>'status' IN ('running','publishing')
            AND meta->'available'='true'::jsonb
            AND status IN ('running','publishing')
            AND (status='publishing' OR lease_until>now());
        RETURN jsonb_build_object('status',meta->>'status','available',meta->'available',
          'text',COALESCE(output,''));
      END $$;
      REVOKE ALL ON FUNCTION app.study_progress_read(uuid) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION app.study_progress_read(uuid) TO interviewflow_app""")
    op.execute("ALTER FUNCTION app.study_progress_read(uuid) OWNER TO interviewflow_auth_executor")
    op.execute("""CREATE OR REPLACE FUNCTION app.study_job_meta(p_id uuid) RETURNS jsonb
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE j app.study_jobs; visible boolean;
      BEGIN SELECT * INTO j FROM app.study_jobs WHERE id=p_id AND workspace_id=app.request_workspace_id()
        AND owner_user_id=app.request_user_id();
      IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
      visible:=app.study_thread_valid(j.thread_id,false) AND app.study_preview_valid(j.preview_id,false);
      RETURN jsonb_build_object('id',j.id,'thread_id',j.thread_id,'row_version',j.row_version,
        'status',CASE WHEN NOT visible AND j.status<>'cancelled' THEN 'context_invalid' ELSE j.status END,
        'error_code',CASE WHEN NOT visible THEN 'SOURCE_UNAVAILABLE' ELSE j.error_code END,
        'usage',j.usage,'model_name',j.model_name,'model',j.model,
        'available',visible,'assistant_message_id',CASE WHEN visible THEN j.assistant_message_id END,
        'can_retry',visible AND app.study_thread_valid(j.thread_id,true)
          AND j.status IN ('failed','outcome_unknown','insufficient_evidence')
          AND NOT EXISTS(SELECT 1 FROM app.study_jobs newer WHERE newer.thread_id=j.thread_id AND newer.created_at>j.created_at));
      END $$""")
    op.execute("""CREATE FUNCTION app.study_progress_cleanup() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$
      BEGIN
        IF NEW.status NOT IN ('running','publishing') THEN NEW.partial_output:=NULL; END IF;
        RETURN NEW;
      END $$""")
    op.execute("ALTER FUNCTION app.study_progress_cleanup() OWNER TO interviewflow_auth_executor")
    op.execute("REVOKE ALL ON FUNCTION app.study_progress_cleanup() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.study_progress_cleanup() TO interviewflow_auth_executor")
    op.execute("""CREATE TRIGGER study_progress_cleanup
      BEFORE UPDATE OF status ON app.study_jobs
      FOR EACH ROW EXECUTE FUNCTION app.study_progress_cleanup()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
