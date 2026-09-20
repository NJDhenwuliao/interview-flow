"""Private model credentials, durable extraction and source-bound publication."""

from alembic import op

revision = "0007_extraction"
down_revision = "0006_private_workspace"
branch_labels = None
depends_on = None

DOMAIN = (
    "target_profiles target_profile_versions real_interview_cases real_interview_case_versions "
    "real_interview_rounds real_interview_round_versions round_source_links document_segments "
    "question_occurrences questions question_versions occurrence_question_links review_decisions"
).split()


def upgrade():
    op.execute("""DO $$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='interviewflow_worker') THEN
        CREATE ROLE interviewflow_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
        COMMENT ON ROLE interviewflow_worker IS 'InterviewFlow managed role';
      ELSE
        RAISE EXCEPTION 'Worker role already exists; inspect ownership before migration';
      END IF;
    END $$""")
    op.execute("GRANT USAGE ON SCHEMA app,public TO interviewflow_worker")
    op.execute("GRANT SELECT ON public.alembic_version TO interviewflow_worker")
    op.execute("""CREATE TABLE app.model_configs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
      name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
      provider text NOT NULL CHECK(provider='deepseek'),
      model text NOT NULL CHECK(model='deepseek-chat'),
      key_ciphertext text, key_hint text NOT NULL,
      enabled boolean NOT NULL DEFAULT true, is_default boolean NOT NULL DEFAULT false,
      deleted_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(), row_version bigint NOT NULL DEFAULT 1,
      UNIQUE(workspace_id,id), CHECK(row_version>0),
      CHECK(NOT enabled OR (deleted_at IS NULL AND key_ciphertext IS NOT NULL)),
      CHECK(NOT is_default OR enabled)
    )""")
    op.execute("""CREATE UNIQUE INDEX uq_default_model ON app.model_configs(workspace_id,owner_user_id)
                  WHERE is_default AND deleted_at IS NULL""")
    op.execute("""CREATE TABLE app.extraction_jobs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
      document_id uuid NOT NULL, document_version_id uuid NOT NULL,
      model_config_id uuid NOT NULL, config_version bigint NOT NULL,
      provider text NOT NULL, model text NOT NULL,
      client_request_id uuid NOT NULL, payload_hash text NOT NULL,
      prompt_version text NOT NULL, schema_version integer NOT NULL DEFAULT 1 CHECK(schema_version=1),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','running','awaiting_review','failed','approved','rejected','cancelled')),
      consent_at timestamptz NOT NULL DEFAULT now(),
      model_result jsonb, draft_result jsonb, approved_result jsonb,
      usage jsonb NOT NULL DEFAULT '{}', error_code text,
      lease_token uuid, lease_until timestamptz, attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 1),
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0), reviewed_at timestamptz,
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,document_id,document_version_id)
        REFERENCES app.document_versions(workspace_id,document_id,id),
      FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
      CHECK(model_result IS NULL OR jsonb_typeof(model_result)='object'),
      CHECK(draft_result IS NULL OR jsonb_typeof(draft_result)='object'),
      CHECK(approved_result IS NULL OR jsonb_typeof(approved_result)='object'),
      CHECK(status<>'approved' OR approved_result IS NOT NULL)
    )""")
    op.execute("""CREATE UNIQUE INDEX uq_live_extraction ON app.extraction_jobs(workspace_id,document_version_id)
                  WHERE status IN ('queued','running','awaiting_review','approved')""")
    op.execute("CREATE INDEX ix_extraction_queue ON app.extraction_jobs(status,created_at)")
    op.execute("CREATE INDEX ix_extraction_source ON app.extraction_jobs(workspace_id,document_id,created_at)")
    for table in ("model_configs", "extraction_jobs"):
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""CREATE TRIGGER bump_version BEFORE UPDATE ON app.{table}
                       FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        op.execute(f"GRANT SELECT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"""CREATE POLICY extraction_executor ON app.{table} TO interviewflow_auth_executor
                       USING(true) WITH CHECK(true)""")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    op.execute(f"CREATE POLICY model_owner ON app.model_configs TO interviewflow_app USING({owner}) WITH CHECK({owner})")
    visible = """EXISTS(SELECT 1 FROM app.document_versions v
                  WHERE v.workspace_id=extraction_jobs.workspace_id AND v.id=document_version_id)"""
    op.execute(f"""CREATE POLICY extraction_owner ON app.extraction_jobs TO interviewflow_app
                   USING({owner} AND {visible}) WITH CHECK({owner} AND {visible})""")
    op.execute("""GRANT UPDATE(name,key_ciphertext,key_hint,enabled,is_default,deleted_at)
                  ON app.model_configs TO interviewflow_app""")
    op.execute("""GRANT UPDATE(status,draft_result,approved_result,reviewed_at)
                  ON app.extraction_jobs TO interviewflow_app""")

    # Narrow worker functions, not a BYPASSRLS worker or an API-stored user session.
    for table in ("documents", "document_versions"):
        op.execute(f"GRANT SELECT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY extraction_executor ON app.{table} FOR SELECT TO interviewflow_auth_executor USING(true)")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    op.execute("GRANT EXECUTE ON FUNCTION app.request_user_id(),app.request_workspace_id() TO interviewflow_auth_executor")
    functions = {
        "extraction_budget()": """CREATE FUNCTION app.extraction_budget() RETURNS jsonb
          LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT jsonb_build_object('daily',count(*) FILTER(WHERE created_at>now()-interval '24 hours'),
            'active',count(*) FILTER(WHERE status IN ('queued','running')))
          FROM app.extraction_jobs WHERE owner_user_id=app.request_user_id()
            AND workspace_id=app.request_workspace_id() $$""",
        "extraction_eligible(uuid)": """CREATE FUNCTION app.extraction_eligible(p_job uuid)
          RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT EXISTS(SELECT 1 FROM app.extraction_jobs j
            JOIN app.app_users u ON u.id=j.owner_user_id AND u.status='active'
            JOIN app.workspaces w ON w.id=j.workspace_id AND w.owner_user_id=u.id
              AND w.kind='personal' AND w.status='active'
            JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id
              AND m.status='active' AND m.role='owner'
            JOIN app.documents d ON d.id=j.document_id AND d.workspace_id=w.id
              AND d.owner_user_id=u.id AND d.deleted_at IS NULL
              AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
              AND d.current_version_id=j.document_version_id
            JOIN app.document_versions v ON v.id=j.document_version_id AND v.content_status='available'
            JOIN app.model_configs c ON c.id=j.model_config_id AND c.workspace_id=w.id
              AND c.owner_user_id=u.id AND c.enabled AND c.deleted_at IS NULL
              AND c.row_version=j.config_version
            WHERE j.id=p_job) $$""",
        "claim_extraction()": """CREATE FUNCTION app.claim_extraction() RETURNS jsonb
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.extraction_jobs; BEGIN
            UPDATE app.extraction_jobs SET status='failed',error_code='MODEL_OUTCOME_UNKNOWN',
              lease_token=NULL,lease_until=NULL
              WHERE status='running' AND lease_until<clock_timestamp();
            SELECT * INTO job FROM app.extraction_jobs WHERE status='queued'
              ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
            IF job.id IS NULL THEN RETURN NULL; END IF;
            IF NOT app.extraction_eligible(job.id) THEN
              UPDATE app.extraction_jobs SET status='failed',error_code='SOURCE_OR_CONFIG_CHANGED' WHERE id=job.id;
              RETURN jsonb_build_object('skipped',true);
            END IF;
            UPDATE app.extraction_jobs SET status='running',attempts=1,
              lease_token=gen_random_uuid(),lease_until=clock_timestamp()+interval '3 minutes'
              WHERE id=job.id RETURNING * INTO job;
            RETURN (SELECT jsonb_build_object('id',job.id,'lease_token',job.lease_token,
              'provider',job.provider,'model',job.model,'key_ciphertext',c.key_ciphertext,'raw_text',v.raw_text)
              FROM app.model_configs c,app.document_versions v
              WHERE c.id=job.model_config_id AND v.id=job.document_version_id);
          END $$""",
        "finish_extraction(uuid,uuid,jsonb,jsonb,text)": """CREATE FUNCTION app.finish_extraction(
            p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text) RETURNS boolean
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.extraction_jobs; BEGIN
            SELECT * INTO job FROM app.extraction_jobs WHERE id=p_id FOR UPDATE;
            IF job.id IS NULL OR job.status<>'running' OR job.lease_token IS DISTINCT FROM p_lease
              OR job.lease_until<clock_timestamp() THEN RETURN false; END IF;
            IF NOT app.extraction_eligible(p_id) THEN
              p_result:=NULL; p_error:='SOURCE_OR_CONFIG_CHANGED';
            END IF;
            IF p_result IS NOT NULL AND (jsonb_typeof(p_result)<>'object'
                 OR octet_length(p_result::text)>262144) THEN
              RAISE EXCEPTION 'Invalid extraction result';
            END IF;
            UPDATE app.extraction_jobs SET
              status=CASE WHEN p_error IS NULL AND p_result IS NOT NULL THEN 'awaiting_review' ELSE 'failed' END,
              model_result=CASE WHEN p_error IS NULL THEN p_result ELSE NULL END,
              draft_result=CASE WHEN p_error IS NULL THEN p_result ELSE NULL END,
              usage=COALESCE(p_usage,'{}'::jsonb),error_code=left(p_error,80),
              lease_token=NULL,lease_until=NULL WHERE id=p_id;
            RETURN true;
          END $$""",
    }
    for signature, definition in functions.items():
        op.execute(definition)
        op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
        op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
        if signature.startswith("extraction_budget"):
            op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_app")
        elif not signature.startswith("extraction_eligible"):
            op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_worker")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")

    # Provenance on each domain row keeps RLS simple and prevents derived content
    # surviving a source removal or becoming visible through a different join.
    for table in DOMAIN:
        op.execute(f"ALTER TABLE app.{table} ADD COLUMN extraction_job_id uuid")
        op.execute(f"""ALTER TABLE app.{table} ADD FOREIGN KEY(workspace_id,extraction_job_id)
                       REFERENCES app.extraction_jobs(workspace_id,id)""")
        op.execute(f"CREATE INDEX ix_{table}_extraction ON app.{table}(workspace_id,extraction_job_id)")
        policy = f"""workspace_id=app.request_workspace_id() AND EXISTS(
          SELECT 1 FROM app.extraction_jobs j JOIN app.documents d ON d.id=j.document_id
          WHERE j.id={table}.extraction_job_id AND j.workspace_id={table}.workspace_id
          AND j.status IN ('awaiting_review','approved')
          AND d.current_version_id=j.document_version_id AND d.deleted_at IS NULL)"""
        if table == "review_decisions":
            policy = """workspace_id=app.request_workspace_id() AND reviewer_id=app.request_user_id()
              AND EXISTS(SELECT 1 FROM app.extraction_jobs j WHERE j.id=review_decisions.extraction_job_id
                AND j.workspace_id=review_decisions.workspace_id)"""
        op.execute(f"""CREATE POLICY reviewed_source ON app.{table} TO interviewflow_app
                       USING({policy}) WITH CHECK({policy})""")
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
    for table in ("target_profiles", "real_interview_cases", "real_interview_rounds", "questions"):
        op.execute(f"GRANT UPDATE(current_version_id) ON app.{table} TO interviewflow_app")
    # 0003 compares all columns; the newly added provenance column is immutable too.


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade is disabled.")
