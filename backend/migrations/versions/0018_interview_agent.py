"""Private text interviews, fenced graph persistence and auditable model attempts."""
from alembic import op

revision = "0018_interview_agent"
down_revision = "0017_image_imports"
branch_labels = None
depends_on = None

BASE = """id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
 session_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,id), UNIQUE(workspace_id,session_id,id),
 FOREIGN KEY(workspace_id,session_id) REFERENCES app.interview_sessions(workspace_id,id)"""


def table(name, fields):
    op.execute(f"CREATE TABLE app.{name} ({fields})")
    op.execute(f"ALTER TABLE app.{name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE app.{name} FORCE ROW LEVEL SECURITY")
    op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON app.{name} TO interviewflow_auth_executor")
    op.execute(f"""CREATE POLICY interview_executor ON app.{name} TO interviewflow_auth_executor
      USING(true) WITH CHECK(true)""")


def function(signature, body, grantee=None):
    op.execute(body)
    op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
    op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    if grantee:
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO {grantee}")


def upgrade():
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    table("interview_sessions", """id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES app.workspaces(id), owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
      target_profile_version_id uuid, settings jsonb NOT NULL CHECK(jsonb_typeof(settings)='object'),
      mode text NOT NULL CHECK(mode IN ('training','simulation')),
      status text NOT NULL DEFAULT 'draft' CHECK(status IN
        ('draft','preparing','awaiting_confirmation','waiting_user','processing','paused','blocked','completed','cancelled')),
      paused_from text, blocked_stage text, error_code text, row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
      generation_epoch bigint NOT NULL DEFAULT 1 CHECK(generation_epoch>0),
      question_limit integer NOT NULL CHECK(question_limit BETWEEN 1 AND 10),
      followup_limit integer NOT NULL CHECK(followup_limit BETWEEN 0 AND 2),
      model_config_id uuid NOT NULL, config_version bigint NOT NULL,
      embedding_config_id uuid, embedding_config_version bigint,
      consent_at timestamptz, plan_hash text, plan_origin text,
      workflow_version text NOT NULL DEFAULT 'interview_v1', rubric_version text NOT NULL DEFAULT 'interview_rubric_v1',
      policy_version text NOT NULL DEFAULT 'interview_policy_v1', thread_id uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
      current_item_id uuid, next_item_seq bigint NOT NULL DEFAULT 1, next_command_seq bigint NOT NULL DEFAULT 1,
      next_event_seq bigint NOT NULL DEFAULT 1, call_count integer NOT NULL DEFAULT 0 CHECK(call_count>=0),
      retry_count integer NOT NULL DEFAULT 0 CHECK(retry_count BETWEEN 0 AND 2),
      report_status text NOT NULL DEFAULT 'not_requested' CHECK(report_status IN ('not_requested','queued','running','ready','partial','failed')),
      report_epoch bigint NOT NULL DEFAULT 1, end_reason text, started_at timestamptz, finished_at timestamptz,
      deleted_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      client_request_id uuid NOT NULL, request_hash text NOT NULL,
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,target_profile_version_id) REFERENCES app.target_profile_versions(workspace_id,id),
      FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
      FOREIGN KEY(workspace_id,embedding_config_id) REFERENCES app.embedding_configs(workspace_id,id),
      CHECK(status<>'completed' OR finished_at IS NOT NULL),
      CHECK(deleted_at IS NOT NULL OR target_profile_version_id IS NOT NULL)""")
    table("interview_candidates", BASE + """, question_id uuid NOT NULL, question_version_id uuid NOT NULL,
      ordinal integer NOT NULL, UNIQUE(workspace_id,session_id,question_id),
      FOREIGN KEY(workspace_id,question_id,question_version_id) REFERENCES app.question_versions(workspace_id,question_id,id)""")
    table("interview_candidate_sources", BASE + """, candidate_id uuid NOT NULL, occurrence_id uuid NOT NULL,
      document_id uuid NOT NULL, document_version_id uuid NOT NULL, classification_version integer NOT NULL,
      review_origin text NOT NULL CHECK(review_origin IN ('manual','automatic')),
      FOREIGN KEY(workspace_id,session_id,candidate_id) REFERENCES app.interview_candidates(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,occurrence_id) REFERENCES app.question_occurrences(workspace_id,id),
      FOREIGN KEY(workspace_id,document_id,document_version_id) REFERENCES app.document_versions(workspace_id,document_id,id),
      UNIQUE(workspace_id,candidate_id,occurrence_id)""")
    table("interview_reference_sources", BASE + """, document_id uuid NOT NULL, document_version_id uuid NOT NULL,
      index_id uuid, UNIQUE(workspace_id,session_id,document_id),
      FOREIGN KEY(workspace_id,document_id,document_version_id) REFERENCES app.document_versions(workspace_id,document_id,id),
      FOREIGN KEY(workspace_id,index_id) REFERENCES app.retrieval_indexes(workspace_id,id)""")
    table("interview_plan_items", BASE + """, ordinal integer NOT NULL, candidate_id uuid NOT NULL,
      depth text NOT NULL CHECK(depth IN ('basic','principles','tradeoffs')), reason text NOT NULL CHECK(length(reason)<=300),
      state text NOT NULL DEFAULT 'selected' CHECK(state IN ('selected','asked','covered','skipped')),
      UNIQUE(workspace_id,session_id,ordinal), UNIQUE(workspace_id,session_id,candidate_id),
      FOREIGN KEY(workspace_id,session_id,candidate_id) REFERENCES app.interview_candidates(workspace_id,session_id,id)""")
    table("interview_items", BASE + """, sequence_no bigint NOT NULL, kind text NOT NULL CHECK(kind IN ('main','follow_up')),
      parent_item_id uuid, root_item_id uuid, plan_item_id uuid NOT NULL, question_id uuid NOT NULL,
      question_version_id uuid NOT NULL, prompt_text text NOT NULL CHECK(length(prompt_text) BETWEEN 1 AND 2000),
      prompt_hash text NOT NULL, depth text NOT NULL, status text NOT NULL DEFAULT 'waiting'
      CHECK(status IN ('waiting','answered','skipped','closed')), step_key text NOT NULL,
      UNIQUE(workspace_id,session_id,sequence_no), UNIQUE(workspace_id,session_id,step_key),
      FOREIGN KEY(workspace_id,session_id,parent_item_id) REFERENCES app.interview_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,root_item_id) REFERENCES app.interview_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,plan_item_id) REFERENCES app.interview_plan_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,question_id,question_version_id) REFERENCES app.question_versions(workspace_id,question_id,id),
      CHECK((kind='main' AND parent_item_id IS NULL AND root_item_id IS NULL) OR
            (kind='follow_up' AND parent_item_id IS NOT NULL AND root_item_id IS NOT NULL))""")
    op.execute("""ALTER TABLE app.interview_sessions ADD FOREIGN KEY(workspace_id,id,current_item_id)
      REFERENCES app.interview_items(workspace_id,session_id,id) DEFERRABLE INITIALLY DEFERRED""")
    table("interview_answers", BASE + """, item_id uuid NOT NULL, owner_user_id uuid NOT NULL,
      current_version_id uuid, UNIQUE(workspace_id,session_id,item_id),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id)""")
    table("interview_answer_versions", BASE + """, answer_id uuid NOT NULL, version_no integer NOT NULL DEFAULT 1,
      body text NOT NULL CHECK(length(btrim(body)) BETWEEN 1 AND 8000), submission_key uuid NOT NULL,
      payload_hash text NOT NULL, input_kind text NOT NULL DEFAULT 'text' CHECK(input_kind='text'),
      UNIQUE(workspace_id,session_id,submission_key), UNIQUE(workspace_id,answer_id,version_no),
      UNIQUE(workspace_id,answer_id,id),
      FOREIGN KEY(workspace_id,session_id,answer_id) REFERENCES app.interview_answers(workspace_id,session_id,id)""")
    op.execute("""ALTER TABLE app.interview_answers ADD FOREIGN KEY(workspace_id,id,current_version_id)
      REFERENCES app.interview_answer_versions(workspace_id,answer_id,id) DEFERRABLE INITIALLY DEFERRED""")
    table("interview_answer_drafts", BASE + """, item_id uuid NOT NULL, body text NOT NULL CHECK(length(body)<=8000),
      row_version bigint NOT NULL DEFAULT 1, expires_at timestamptz NOT NULL DEFAULT now()+interval '7 days',
      UNIQUE(workspace_id,session_id,item_id),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id)""")
    table("interview_commands", BASE + """, sequence_no bigint NOT NULL, kind text NOT NULL
      CHECK(kind IN ('prepare','confirm','answer','skip','pause','resume','finish','retry','continue','rebind','report_retry')),
      item_id uuid, answer_version_id uuid, request_key uuid NOT NULL, payload_hash text NOT NULL,
      consumed_at timestamptz, UNIQUE(workspace_id,session_id,sequence_no), UNIQUE(workspace_id,session_id,request_key),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,answer_version_id) REFERENCES app.interview_answer_versions(workspace_id,session_id,id)""")
    table("interview_runs", BASE + """, stage text NOT NULL CHECK(stage IN ('interview','report')),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','parked','done','blocked','cancelled')),
      lease_token uuid, lease_until timestamptz, epoch bigint, error_code text,
      UNIQUE(workspace_id,session_id,stage)""")
    table("interview_invocations", BASE + """, run_id uuid NOT NULL, step_key text NOT NULL,
      input_hash text NOT NULL, attempt_no integer NOT NULL, retry_revision integer NOT NULL,
      execution_token uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('plan','evaluation','report','embedding')),
      model_snapshot jsonb NOT NULL, status text NOT NULL CHECK(status IN ('started','succeeded','failed','outcome_unknown')),
      result jsonb, usage jsonb NOT NULL DEFAULT '{}', error_code text, finished_at timestamptz,
      UNIQUE(workspace_id,session_id,step_key,input_hash,attempt_no),
      FOREIGN KEY(workspace_id,session_id,run_id) REFERENCES app.interview_runs(workspace_id,session_id,id)""")
    table("interview_evidence_bundles", BASE + """, item_id uuid NOT NULL, query_hash text NOT NULL,
      effective_strategy text NOT NULL, fallback_reason text, retrieval_version text NOT NULL,
      UNIQUE(workspace_id,session_id,item_id),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id)""")
    table("interview_evidence_chunks", BASE + """, bundle_id uuid NOT NULL, chunk_id uuid NOT NULL,
      document_version_id uuid NOT NULL, label text NOT NULL, ordinal integer NOT NULL, score double precision,
      UNIQUE(workspace_id,bundle_id,label),
      FOREIGN KEY(workspace_id,session_id,bundle_id) REFERENCES app.interview_evidence_bundles(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,chunk_id) REFERENCES app.retrieval_chunks(workspace_id,id),
      FOREIGN KEY(workspace_id,document_version_id) REFERENCES app.document_versions(workspace_id,id)""")
    table("interview_evaluations", BASE + """, item_id uuid NOT NULL, answer_version_id uuid NOT NULL,
      invocation_id uuid NOT NULL, bundle_id uuid NOT NULL, rubric_version text NOT NULL,
      limitations text NOT NULL, action text NOT NULL CHECK(action IN ('follow_up','next_question','finish')),
      follow_up text NOT NULL DEFAULT '', UNIQUE(workspace_id,session_id,item_id),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,answer_version_id) REFERENCES app.interview_answer_versions(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,invocation_id) REFERENCES app.interview_invocations(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,bundle_id) REFERENCES app.interview_evidence_bundles(workspace_id,session_id,id)""")
    table("interview_assessments", BASE + """, evaluation_id uuid NOT NULL, dimension text NOT NULL,
      state text NOT NULL CHECK(state IN ('scored','insufficient_evidence','not_applicable')),
      score integer CHECK(score BETWEEN 0 AND 4), rationale text NOT NULL CHECK(length(rationale)<=1200),
      uncertainty text NOT NULL, UNIQUE(workspace_id,evaluation_id,dimension),
      CHECK((state='scored')=(score IS NOT NULL)),
      FOREIGN KEY(workspace_id,session_id,evaluation_id) REFERENCES app.interview_evaluations(workspace_id,session_id,id)""")
    table("interview_assessment_evidence", BASE + """, assessment_id uuid NOT NULL, answer_version_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('quote','omission')), char_start integer, char_end integer,
      quote text NOT NULL DEFAULT '', CHECK((kind='omission' AND char_start IS NULL AND char_end IS NULL AND quote='')
        OR (kind='quote' AND char_start>=0 AND char_end>char_start)),
      FOREIGN KEY(workspace_id,session_id,assessment_id) REFERENCES app.interview_assessments(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,answer_version_id) REFERENCES app.interview_answer_versions(workspace_id,session_id,id)""")
    table("interview_assessment_references", BASE + """, assessment_id uuid NOT NULL, evidence_id uuid NOT NULL,
      UNIQUE(workspace_id,assessment_id,evidence_id),
      FOREIGN KEY(workspace_id,session_id,assessment_id) REFERENCES app.interview_assessments(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,evidence_id) REFERENCES app.interview_evidence_chunks(workspace_id,session_id,id)""")
    table("interview_reports", BASE + """, version_no integer NOT NULL, cutoff_at timestamptz NOT NULL,
      summary jsonb NOT NULL, result jsonb, invocation_id uuid, input_hash text NOT NULL,
      UNIQUE(workspace_id,session_id,version_no),
      FOREIGN KEY(workspace_id,session_id,invocation_id) REFERENCES app.interview_invocations(workspace_id,session_id,id)""")
    table("interview_report_evaluations", BASE + """, report_id uuid NOT NULL, evaluation_id uuid NOT NULL,
      UNIQUE(workspace_id,report_id,evaluation_id),
      FOREIGN KEY(workspace_id,session_id,report_id) REFERENCES app.interview_reports(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,evaluation_id) REFERENCES app.interview_evaluations(workspace_id,session_id,id)""")
    table("interview_events", BASE + """, sequence_no bigint NOT NULL, event_kind text NOT NULL,
      UNIQUE(workspace_id,session_id,sequence_no)""")
    table("interview_tool_calls", BASE + """, run_id uuid NOT NULL,
      tool_name text NOT NULL, action text, input_hash text NOT NULL, result_hash text,
      FOREIGN KEY(workspace_id,session_id,run_id) REFERENCES app.interview_runs(workspace_id,session_id,id)""")
    table("interview_checkpoints", BASE + """, thread_id text NOT NULL, namespace text NOT NULL,
      checkpoint_id text NOT NULL, parent_id text, payload jsonb NOT NULL CHECK(pg_column_size(payload)<=262144),
      metadata jsonb NOT NULL, UNIQUE(workspace_id,thread_id,namespace,checkpoint_id)""")
    table("interview_checkpoint_writes", BASE + """, thread_id text NOT NULL, namespace text NOT NULL,
      checkpoint_id text NOT NULL, task_id text NOT NULL, write_index integer NOT NULL,
      channel text NOT NULL, payload jsonb NOT NULL CHECK(pg_column_size(payload)<=262144),
      task_path text NOT NULL DEFAULT '',
      UNIQUE(workspace_id,thread_id,namespace,checkpoint_id,task_id,write_index)""")
    op.execute("CREATE INDEX ix_interview_owner ON app.interview_sessions(owner_user_id,created_at DESC,id DESC)")
    op.execute("CREATE INDEX ix_interview_queue ON app.interview_runs(status,created_at,id)")
    op.execute("CREATE INDEX ix_interview_sources ON app.interview_candidate_sources(document_id)")
    op.execute("CREATE INDEX ix_interview_reference_versions ON app.interview_reference_sources(document_id)")
    op.execute("CREATE INDEX ix_interview_bundle_chunks ON app.interview_evidence_chunks(chunk_id)")
    op.execute("CREATE INDEX ix_interview_steps ON app.interview_invocations(session_id,step_key,input_hash,attempt_no DESC)")
    op.execute("""CREATE UNIQUE INDEX uq_interview_writer ON app.interview_runs(session_id) WHERE status='running'""")
    op.execute("""CREATE TRIGGER bump_version BEFORE UPDATE ON app.interview_sessions
      FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")
    for name in ("interview_answer_versions", "interview_assessments", "interview_assessment_evidence",
                 "interview_assessment_references", "interview_reports", "interview_report_evaluations"):
        op.execute(f"""CREATE TRIGGER protect_content BEFORE UPDATE ON app.{name}
          FOR EACH ROW EXECUTE FUNCTION app.protect_version_content('')""")
    # Executing functions can read relevant domain facts; LOGIN workers cannot.
    for name in ("library_terms", "occurrence_classifications", "retrieval_chunks", "document_segments",
                 "chunk_embeddings", "retrieval_indexes", "retrieval_index_items", "embedding_configs"):
        op.execute(f"GRANT SELECT ON app.{name} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY interview_reference_executor ON app.{name} FOR SELECT TO interviewflow_auth_executor USING(true)")
    function("interview_owner(uuid)", """CREATE FUNCTION app.interview_owner(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_sessions s WHERE s.id=p_id AND s.deleted_at IS NULL
        AND s.workspace_id=app.request_workspace_id() AND s.owner_user_id=app.request_user_id()) $$""", "interviewflow_app")
    function("interview_candidate_valid(uuid,boolean)", """CREATE FUNCTION app.interview_candidate_valid(p_id uuid,p_current boolean)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_candidates x JOIN app.questions q ON q.id=x.question_id
        AND q.workspace_id=x.workspace_id AND q.deleted_at IS NULL AND q.status='approved'
        JOIN app.interview_sessions s ON s.id=x.session_id AND s.deleted_at IS NULL AND q.owner_user_id=s.owner_user_id
        JOIN app.interview_candidate_sources cs ON cs.candidate_id=x.id
        JOIN app.question_occurrences o ON o.id=cs.occurrence_id AND o.invalidated_at IS NULL AND o.review_state='approved'
        JOIN app.occurrence_question_links l ON l.occurrence_id=o.id AND l.question_id=q.id
          AND l.status='accepted' AND l.valid_to IS NULL
        JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.status='approved'
        JOIN app.documents d ON d.id=cs.document_id AND d.current_version_id=cs.document_version_id
          AND d.deleted_at IS NULL AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
        WHERE x.id=p_id AND (NOT p_current OR q.current_version_id=x.question_version_id)
          AND j.document_id=d.id AND j.document_version_id=d.current_version_id
          AND j.review_origin=cs.review_origin AND cs.classification_version=COALESCE(
            (SELECT max(version_no) FROM app.occurrence_classifications WHERE occurrence_id=o.id),0)) $$""")
    function("interview_references_valid(uuid)", """CREATE FUNCTION app.interview_references_valid(p_id uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT NOT EXISTS(SELECT 1 FROM app.interview_reference_sources x
        JOIN app.documents d ON d.id=x.document_id JOIN app.document_versions v ON v.id=x.document_version_id
        WHERE x.session_id=p_id AND (d.deleted_at IS NOT NULL OR d.license_state='revoked'
          OR d.publication_state='withdrawn' OR v.content_status<>'available')) $$""")
    function("interview_item_valid(uuid)", """CREATE FUNCTION app.interview_item_valid(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_items i JOIN app.interview_plan_items p ON p.id=i.plan_item_id
        WHERE i.id=p_id AND app.interview_candidate_valid(p.candidate_id,false)) $$""")
    function("interview_item_visible(uuid)", """CREATE FUNCTION app.interview_item_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_items i WHERE i.id=p_id
        AND app.interview_owner(i.session_id) AND app.interview_item_valid(i.id)) $$""", "interviewflow_app")
    function("interview_report_inputs_valid(uuid)", """CREATE FUNCTION app.interview_report_inputs_valid(p_id uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT app.interview_references_valid(p_id) AND NOT EXISTS(
        SELECT 1 FROM app.interview_evaluations e WHERE e.session_id=p_id AND NOT app.interview_item_valid(e.item_id)) $$""")
    function("interview_feedback_visible(uuid)", """CREATE FUNCTION app.interview_feedback_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_evaluations e JOIN app.interview_sessions s ON s.id=e.session_id
        JOIN app.interview_items i ON i.id=e.item_id JOIN app.interview_plan_items p ON p.id=i.plan_item_id
        WHERE e.id=p_id AND app.interview_owner(s.id) AND app.interview_item_visible(i.id)
          AND app.interview_references_valid(s.id) AND
          (s.status='completed' OR (s.mode='training' AND p.state IN ('covered','skipped')))) $$""", "interviewflow_app")
    function("interview_report_visible(uuid)", """CREATE FUNCTION app.interview_report_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_reports r WHERE r.id=p_id AND app.interview_owner(r.session_id)
        AND app.interview_references_valid(r.session_id)
        AND NOT EXISTS(SELECT 1 FROM app.interview_report_evaluations l JOIN app.interview_evaluations e ON e.id=l.evaluation_id
          WHERE l.report_id=r.id AND NOT app.interview_item_visible(e.item_id))) $$""", "interviewflow_app")
    # A forged UUID setting cannot become worker authority: lease, epoch, stage and owner are rechecked.
    function("interview_run_valid(uuid,uuid)", """CREATE FUNCTION app.interview_run_valid(p_run uuid,p_lease uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.interview_runs r JOIN app.interview_sessions s ON s.id=r.session_id
        JOIN app.app_users u ON u.id=s.owner_user_id AND u.status='active'
        JOIN app.workspaces w ON w.id=s.workspace_id AND w.owner_user_id=u.id AND w.status='active'
        WHERE r.id=p_run AND r.status='running' AND r.lease_token=p_lease AND r.lease_until>clock_timestamp()
          AND s.deleted_at IS NULL AND s.workflow_version='interview_v1'
          AND ((r.stage='interview' AND r.epoch=s.generation_epoch AND s.status IN
            ('preparing','awaiting_confirmation','waiting_user','processing','completed'))
            OR (r.stage='report' AND r.epoch=s.report_epoch AND s.status='completed'
              AND s.report_status IN ('running','ready','partial')))) $$""")
    function("interview_event(uuid,text)", """CREATE FUNCTION app.interview_event(p_id uuid,p_kind text) RETURNS void
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ DECLARE s app.interview_sessions; BEGIN
      UPDATE app.interview_sessions SET next_event_seq=next_event_seq+1 WHERE id=p_id RETURNING * INTO s;
      INSERT INTO app.interview_events(workspace_id,session_id,sequence_no,event_kind)
        VALUES(s.workspace_id,s.id,s.next_event_seq-1,p_kind); END $$""")
    function("claim_interview()", """CREATE FUNCTION app.claim_interview() RETURNS jsonb
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE r app.interview_runs; s app.interview_sessions; expired record; BEGIN
      -- Every writer locks session before run, including lease reconciliation.
      FOR expired IN SELECT x.id FROM app.interview_sessions x WHERE EXISTS(
        SELECT 1 FROM app.interview_runs z WHERE z.session_id=x.id AND z.status='running'
          AND z.lease_until<clock_timestamp()) ORDER BY x.id FOR UPDATE OF x SKIP LOCKED LIMIT 20 LOOP
        UPDATE app.interview_invocations a SET status='outcome_unknown',error_code='MODEL_OUTCOME_UNKNOWN',finished_at=now()
          FROM app.interview_runs z WHERE a.run_id=z.id AND a.status='started' AND z.session_id=expired.id
            AND z.status='running' AND z.lease_until<clock_timestamp() AND a.execution_token=z.lease_token;
        UPDATE app.interview_sessions x SET status=CASE WHEN z.stage='interview' THEN 'blocked' ELSE x.status END,
          report_status=CASE WHEN z.stage='report' THEN 'failed' ELSE x.report_status END,
          error_code='MODEL_OUTCOME_UNKNOWN',blocked_stage=CASE WHEN z.stage='report' THEN 'report'
            WHEN NOT EXISTS(SELECT 1 FROM app.interview_plan_items p WHERE p.session_id=x.id) THEN 'plan' ELSE 'evaluation' END
          FROM app.interview_runs z WHERE z.session_id=x.id AND x.id=expired.id AND z.status='running'
            AND z.lease_until<clock_timestamp() AND EXISTS(
              SELECT 1 FROM app.interview_invocations a WHERE a.run_id=z.id AND a.status='outcome_unknown'
                AND a.execution_token=z.lease_token);
        UPDATE app.interview_runs z SET status=CASE WHEN EXISTS(SELECT 1 FROM app.interview_invocations a
          WHERE a.run_id=z.id AND a.status='outcome_unknown' AND a.execution_token=z.lease_token) THEN 'blocked' ELSE 'queued' END,
          lease_token=NULL,lease_until=NULL WHERE session_id=expired.id AND status='running'
            AND lease_until<clock_timestamp();
      END LOOP;
      SELECT z.* INTO r FROM app.interview_runs z JOIN app.interview_sessions x ON x.id=z.session_id
        WHERE z.status='queued' AND x.deleted_at IS NULL
          AND ((z.stage='interview' AND x.status IN ('preparing','processing','waiting_user','awaiting_confirmation','completed'))
            OR (z.stage='report' AND x.status='completed' AND x.report_status IN ('queued','running','ready','partial')))
          AND NOT EXISTS(SELECT 1 FROM app.interview_runs a WHERE a.session_id=x.id AND a.status='running')
        ORDER BY z.created_at,z.id FOR UPDATE OF x SKIP LOCKED LIMIT 1;
      IF r.id IS NULL THEN RETURN NULL; END IF;
      SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id FOR UPDATE;
      PERFORM 1 FROM app.interview_runs WHERE id=r.id FOR UPDATE;
      -- Published terminal work can only complete its checkpoint and release the lease.
      -- A fact-only report needs no active chat model.
      IF NOT ((r.stage='interview' AND s.status='completed') OR
              (r.stage='report' AND s.report_status IN ('ready','partial'))) AND
        (NOT app.interview_references_valid(s.id)
        OR (r.stage='report' AND NOT app.interview_report_inputs_valid(s.id))
        OR ((r.stage='interview' OR EXISTS(SELECT 1 FROM app.interview_assessments a WHERE a.session_id=s.id)) AND NOT EXISTS(
        SELECT 1 FROM app.model_configs m WHERE m.id=s.model_config_id AND m.enabled AND m.deleted_at IS NULL
          AND m.owner_user_id=s.owner_user_id AND m.workspace_id=s.workspace_id AND m.purpose='chat'
          AND m.row_version=s.config_version))) THEN
        UPDATE app.interview_sessions SET status=CASE WHEN r.stage='interview' THEN 'blocked' ELSE status END,
          report_status=CASE WHEN r.stage='report' THEN 'failed' ELSE report_status END,
          error_code='SOURCE_OR_CONFIG_CHANGED',blocked_stage=CASE WHEN r.stage='report' THEN 'report'
            WHEN NOT EXISTS(SELECT 1 FROM app.interview_plan_items p WHERE p.session_id=s.id) THEN 'plan' ELSE 'evaluation' END WHERE id=s.id;
        UPDATE app.interview_runs SET status='blocked' WHERE id=r.id;
        RETURN jsonb_build_object('skipped',true); END IF;
      UPDATE app.interview_runs SET status='running',lease_token=gen_random_uuid(),
        lease_until=clock_timestamp()+interval '3 minutes',
        epoch=CASE WHEN stage='report' THEN s.report_epoch ELSE s.generation_epoch END WHERE id=r.id RETURNING * INTO r;
      IF r.stage='report' AND s.report_status NOT IN ('ready','partial') THEN
        UPDATE app.interview_sessions SET report_status='running' WHERE id=s.id; END IF;
      RETURN jsonb_build_object('run_id',r.id,'lease',r.lease_token,'stage',r.stage,'session_id',s.id,
        'thread_id',CASE WHEN r.stage='report' THEN 'report:'||s.thread_id::text ELSE s.thread_id::text END); END $$""", "interviewflow_worker")
    function("interview_heartbeat(uuid,uuid)", """CREATE FUNCTION app.interview_heartbeat(p_run uuid,p_lease uuid)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
      IF NOT app.interview_run_valid(p_run,p_lease) THEN RETURN false; END IF;
      UPDATE app.interview_runs SET lease_until=clock_timestamp()+interval '3 minutes' WHERE id=p_run; RETURN true; END $$""", "interviewflow_worker")
    function("interview_checkpoint(uuid,uuid,text,jsonb)", CHECKPOINT, "interviewflow_worker")
    function("interview_worker_read(uuid,uuid)", WORKER_READ, "interviewflow_worker")
    function("interview_invocation(uuid,uuid,text,jsonb)", INVOCATION, "interviewflow_worker")
    function("interview_worker_step(uuid,uuid,text,jsonb)", STEP, "interviewflow_worker")
    function("interview_retrieve(uuid,uuid,uuid,text,text)", RETRIEVE, "interviewflow_worker")
    function("interview_audit_tool(uuid,uuid,text,text,text)", """CREATE FUNCTION app.interview_audit_tool(
      p_run uuid,p_lease uuid,p_tool text,p_action text,p_hash text) RETURNS uuid
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE r app.interview_runs; i uuid; BEGIN
      IF NOT app.interview_run_valid(p_run,p_lease) OR p_tool NOT IN
        ('interview_worker_read','interview_worker_step','interview_invocation','interview_retrieve','interview_heartbeat')
        OR length(COALESCE(p_action,''))>40 OR p_hash !~ '^[0-9a-f]{64}$'
        THEN RAISE EXCEPTION 'Tool scope invalid' USING ERRCODE='42501'; END IF;
      SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
      INSERT INTO app.interview_tool_calls(workspace_id,session_id,run_id,tool_name,action,input_hash)
        VALUES(r.workspace_id,r.session_id,r.id,p_tool,p_action,p_hash) RETURNING id INTO i; RETURN i; END $$""", "interviewflow_worker")
    function("interview_cleanup()", """CREATE FUNCTION app.interview_cleanup() RETURNS integer
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ DECLARE n integer; target record; BEGIN
      DELETE FROM app.interview_answer_drafts WHERE expires_at<now() OR session_id IN
        (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL OR status='completed');
      GET DIAGNOSTICS n=ROW_COUNT;
      DELETE FROM app.interview_checkpoint_writes WHERE session_id IN
        (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL
          OR finished_at<now()-interval '30 days');
      DELETE FROM app.interview_checkpoints WHERE session_id IN
        (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL
          OR finished_at<now()-interval '30 days');
      -- Version rows are immutable while visible, and removable only after a tombstone.
      -- Delete in FK order. Keep only minimal session/run/usage audit metadata.
      UPDATE app.interview_sessions SET current_item_id=NULL,settings='{}'
        WHERE deleted_at IS NOT NULL AND (current_item_id IS NOT NULL OR settings<>'{}'::jsonb);
      UPDATE app.interview_invocations SET result=NULL WHERE session_id IN
        (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL) AND result IS NOT NULL;
      DELETE FROM app.interview_report_evaluations WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_reports WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_assessment_references WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_assessment_evidence WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_assessments WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_evaluations WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_commands WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_evidence_chunks WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_evidence_bundles WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      UPDATE app.interview_answers SET current_version_id=NULL WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_answer_versions WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_answers WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_items WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_plan_items WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_candidate_sources WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_candidates WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      DELETE FROM app.interview_reference_sources WHERE session_id IN (SELECT id FROM app.interview_sessions WHERE deleted_at IS NOT NULL);
      -- A session target is created solely for this session. Shared goals are never removed.
      FOR target IN SELECT s.id AS session_id,v.id AS version_id,p.id AS profile_id
        FROM app.interview_sessions s JOIN app.target_profile_versions v ON v.id=s.target_profile_version_id
        JOIN app.target_profiles p ON p.id=v.profile_id
        WHERE s.deleted_at IS NOT NULL AND p.profile_kind='session_target'
          AND NOT EXISTS(SELECT 1 FROM app.interview_sessions other
            WHERE other.id<>s.id AND other.target_profile_version_id=v.id) LOOP
        UPDATE app.interview_sessions SET target_profile_version_id=NULL WHERE id=target.session_id;
        UPDATE app.target_profiles SET current_version_id=NULL WHERE id=target.profile_id;
        DELETE FROM app.target_profile_versions WHERE id=target.version_id;
        DELETE FROM app.target_profiles WHERE id=target.profile_id;
      END LOOP;
      RETURN n; END $$""", "interviewflow_worker")
    # RLS restricts simulation feedback even if a caller directly requests a child object.
    names = ["interview_candidates", "interview_candidate_sources", "interview_reference_sources",
             "interview_plan_items", "interview_items", "interview_answers", "interview_answer_versions",
             "interview_answer_drafts", "interview_commands", "interview_runs", "interview_events",
             "interview_evidence_bundles", "interview_evidence_chunks", "interview_evaluations",
             "interview_assessments", "interview_assessment_evidence", "interview_assessment_references",
             "interview_reports", "interview_report_evaluations"]
    op.execute("GRANT SELECT,INSERT,UPDATE ON app.interview_sessions TO interviewflow_app")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() AND deleted_at IS NULL"
    op.execute(f"CREATE POLICY interview_owner ON app.interview_sessions TO interviewflow_app USING({owner}) WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())")
    for name in names:
        visible = f"app.interview_owner(session_id)"
        if name == "interview_evaluations":
            visible += " AND app.interview_feedback_visible(id)"
        elif name == "interview_assessments":
            visible += " AND app.interview_feedback_visible(evaluation_id)"
        elif name in ("interview_assessment_evidence", "interview_assessment_references"):
            visible += " AND EXISTS(SELECT 1 FROM app.interview_assessments a WHERE a.id=assessment_id)"
        elif name == "interview_reports":
            visible += " AND app.interview_report_visible(id)"
        elif name == "interview_report_evaluations":
            visible += " AND app.interview_report_visible(report_id)"
        elif name in ("interview_evidence_bundles", "interview_evidence_chunks"):
            visible += " AND EXISTS(SELECT 1 FROM app.interview_evaluations e WHERE e.bundle_id=" + (
                "interview_evidence_bundles.id" if name == "interview_evidence_bundles" else "interview_evidence_chunks.bundle_id") + " AND app.interview_feedback_visible(e.id))"
        elif name in ("interview_candidates", "interview_candidate_sources", "interview_plan_items"):
            visible += """ AND EXISTS(SELECT 1 FROM app.interview_sessions s WHERE s.id=session_id
              AND (s.mode='training' OR s.status='completed'))"""
        op.execute(f"GRANT SELECT ON app.{name} TO interviewflow_app")
        op.execute(f"CREATE POLICY interview_read ON app.{name} FOR SELECT TO interviewflow_app USING({visible})")
    # Candidate/plan manifest is created/read by narrow API functions to avoid leaking simulation questions.
    function("interview_api_manifest(uuid)", """CREATE FUNCTION app.interview_api_manifest(p_id uuid) RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT CASE WHEN app.interview_owner(p_id) THEN jsonb_build_object(
        'candidates',COALESCE((SELECT jsonb_agg(to_jsonb(c)||jsonb_build_object('available',
          app.interview_candidate_valid(c.id,false))) FROM app.interview_candidates c WHERE c.session_id=p_id),'[]'),
        'plans',COALESCE((SELECT jsonb_agg(jsonb_build_object('id',p.id,'ordinal',p.ordinal,'depth',p.depth,
          'state',p.state,'reason',p.reason,'candidate_id',p.candidate_id)) FROM app.interview_plan_items p WHERE p.session_id=p_id),'[]')) END $$""", "interviewflow_app")
    function("interview_submit_item(uuid,uuid,boolean)", """CREATE FUNCTION app.interview_submit_item(
      p_session uuid,p_item uuid,p_skip boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,app AS $$ BEGIN
      PERFORM 1 FROM app.interview_sessions WHERE id=p_session FOR UPDATE;
      IF NOT app.interview_owner(p_session) OR NOT EXISTS(SELECT 1 FROM app.interview_sessions s
        JOIN app.interview_items i ON i.id=s.current_item_id AND i.session_id=s.id WHERE s.id=p_session
          AND s.status='waiting_user' AND i.id=p_item AND i.status='waiting')
        THEN RAISE EXCEPTION 'Item not current' USING ERRCODE='42501'; END IF;
      UPDATE app.interview_items SET status=CASE WHEN p_skip THEN 'skipped' ELSE 'answered' END WHERE id=p_item;
      PERFORM app.interview_event(p_session,CASE WHEN p_skip THEN 'item_skipped' ELSE 'answer_submitted' END);
      END $$""", "interviewflow_app")
    function("interview_api_usage(uuid)", """CREATE FUNCTION app.interview_api_usage(p_session uuid)
      RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT CASE WHEN app.interview_owner(p_session) THEN jsonb_build_object(
        'attempts',count(*),'unknown_attempts',count(*) FILTER(WHERE status='outcome_unknown'),
        'known_tokens',COALESCE(sum((usage->>'total_tokens')::bigint),0),
        'unreported_usage',count(*) FILTER(WHERE usage->>'total_tokens' IS NULL),
        'cost',NULL) END FROM app.interview_invocations WHERE session_id=p_session $$""", "interviewflow_app")
    function("interview_remove(uuid,bigint)", """CREATE FUNCTION app.interview_remove(p_session uuid,p_version bigint)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
      PERFORM 1 FROM app.interview_sessions WHERE id=p_session FOR UPDATE;
      IF NOT app.interview_owner(p_session) OR NOT EXISTS(SELECT 1 FROM app.interview_sessions
        WHERE id=p_session AND row_version=p_version) THEN RETURN false; END IF;
      UPDATE app.interview_runs SET status='cancelled' WHERE session_id=p_session;
      UPDATE app.interview_sessions SET deleted_at=now(),generation_epoch=generation_epoch+1,
        report_epoch=report_epoch+1 WHERE id=p_session;
      RETURN true; END $$""", "interviewflow_app")
    function("interview_command_event(uuid)", """CREATE FUNCTION app.interview_command_event(p_command uuid)
      RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE cmd app.interview_commands; BEGIN
      SELECT * INTO cmd FROM app.interview_commands WHERE id=p_command;
      IF cmd.id IS NULL OR NOT app.interview_owner(cmd.session_id) THEN
        RAISE EXCEPTION 'Command unavailable' USING ERRCODE='42501'; END IF;
      PERFORM app.interview_event(cmd.session_id,'command_'||cmd.kind); END $$""", "interviewflow_app")
    for name in ("interview_candidates", "interview_candidate_sources", "interview_reference_sources",
                 "interview_answers", "interview_answer_versions", "interview_answer_drafts", "interview_commands",
                 "interview_runs"):
        op.execute(f"GRANT INSERT,UPDATE ON app.{name} TO interviewflow_app")
        op.execute(f"CREATE POLICY interview_write ON app.{name} FOR INSERT TO interviewflow_app WITH CHECK(app.interview_owner(session_id) AND workspace_id=app.request_workspace_id())")
        if name not in ("interview_answer_versions", "interview_candidates", "interview_candidate_sources"):
            op.execute(f"CREATE POLICY interview_update ON app.{name} FOR UPDATE TO interviewflow_app USING(app.interview_owner(session_id)) WITH CHECK(app.interview_owner(session_id))")
    op.execute("GRANT DELETE ON app.interview_answer_drafts TO interviewflow_app")
    op.execute("CREATE POLICY interview_delete_draft ON app.interview_answer_drafts FOR DELETE TO interviewflow_app USING(app.interview_owner(session_id))")
    # Existing private target grants are INSERT/SELECT; session_target must be explicitly permitted.
    op.execute("GRANT UPDATE,DELETE ON app.target_profiles,app.target_profile_versions TO interviewflow_auth_executor")
    for name in ("target_profiles", "target_profile_versions"):
        op.execute(f"""CREATE POLICY interview_target_executor ON app.{name} TO interviewflow_auth_executor
          USING(true) WITH CHECK(true)""")
    op.execute("GRANT INSERT,SELECT ON app.target_profiles,app.target_profile_versions TO interviewflow_app")
    for name in ("target_profiles", "target_profile_versions"):
        predicate = ("owner_user_id=app.request_user_id() AND profile_kind='session_target'"
                     if name == "target_profiles" else """EXISTS(SELECT 1 FROM app.target_profiles p
                     WHERE p.id=profile_id AND p.profile_kind='session_target' AND p.owner_user_id=app.request_user_id())""")
        op.execute(f"""CREATE POLICY interview_target ON app.{name} TO interviewflow_app
          USING(workspace_id=app.request_workspace_id() AND {predicate})
          WITH CHECK(workspace_id=app.request_workspace_id() AND {predicate})""")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")


CHECKPOINT = """CREATE FUNCTION app.interview_checkpoint(p_run uuid,p_lease uuid,p_op text,p_data jsonb)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE r app.interview_runs; s app.interview_sessions; t text; n text; v jsonb; BEGIN
 SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
 SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id FOR UPDATE;
 IF NOT app.interview_run_valid(p_run,p_lease) THEN RAISE EXCEPTION 'Expired execution' USING ERRCODE='42501'; END IF;
 t=CASE WHEN r.stage='report' THEN 'report:'||s.thread_id::text ELSE s.thread_id::text END;
 n=COALESCE(p_data->>'namespace','');
 IF p_data->>'thread_id' IS DISTINCT FROM t OR length(n)>200 OR pg_column_size(p_data)>262144
   THEN RAISE EXCEPTION 'Checkpoint scope mismatch' USING ERRCODE='42501'; END IF;
 IF p_op='get' THEN
   SELECT jsonb_build_object('checkpoint_id',c.checkpoint_id,'parent_id',c.parent_id,'payload',c.payload,
     'metadata',c.metadata,'writes',COALESCE((SELECT jsonb_agg(to_jsonb(w) ORDER BY w.task_id,w.write_index)
       FROM app.interview_checkpoint_writes w WHERE w.thread_id=t AND w.namespace=n AND w.checkpoint_id=c.checkpoint_id),'[]'))
   INTO v FROM app.interview_checkpoints c WHERE c.thread_id=t AND c.namespace=n
     AND (p_data->>'checkpoint_id' IS NULL OR c.checkpoint_id=p_data->>'checkpoint_id')
   ORDER BY c.checkpoint_id DESC LIMIT 1; RETURN v;
 ELSIF p_op='list' THEN
   RETURN COALESCE((SELECT jsonb_agg(to_jsonb(c) ORDER BY c.checkpoint_id DESC) FROM (
     SELECT * FROM app.interview_checkpoints x WHERE x.thread_id=t AND x.namespace=n
       AND (p_data->>'before' IS NULL OR x.checkpoint_id<p_data->>'before')
       ORDER BY x.checkpoint_id DESC LIMIT LEAST(COALESCE((p_data->>'limit')::integer,50),100)) c),'[]');
 ELSIF p_op='put' THEN
   INSERT INTO app.interview_checkpoints(workspace_id,session_id,thread_id,namespace,checkpoint_id,parent_id,payload,metadata)
     VALUES(s.workspace_id,s.id,t,n,p_data->>'checkpoint_id',p_data->>'parent_id',p_data->'payload',p_data->'metadata')
     ON CONFLICT(workspace_id,thread_id,namespace,checkpoint_id) DO NOTHING;
 ELSIF p_op='writes' THEN
   FOR v IN SELECT * FROM jsonb_array_elements(p_data->'writes') LOOP
     INSERT INTO app.interview_checkpoint_writes(workspace_id,session_id,thread_id,namespace,checkpoint_id,
       task_id,write_index,channel,payload,task_path) VALUES(s.workspace_id,s.id,t,n,p_data->>'checkpoint_id',
       p_data->>'task_id',(v->>'index')::integer,v->>'channel',v->'payload',COALESCE(p_data->>'task_path',''))
       ON CONFLICT(workspace_id,thread_id,namespace,checkpoint_id,task_id,write_index)
       DO UPDATE SET payload=CASE WHEN EXCLUDED.write_index<0 THEN EXCLUDED.payload
         ELSE app.interview_checkpoint_writes.payload END;
   END LOOP;
 ELSIF p_op='delete' THEN
   RAISE EXCEPTION 'Delete requires session tombstone' USING ERRCODE='42501';
 ELSE RAISE EXCEPTION 'Unknown checkpoint action'; END IF;
 RETURN 'true'::jsonb; END $$"""

WORKER_READ = """CREATE FUNCTION app.interview_worker_read(p_run uuid,p_lease uuid) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE r app.interview_runs; s app.interview_sessions; BEGIN
 SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
 IF NOT app.interview_run_valid(p_run,p_lease) THEN RAISE EXCEPTION 'Execution expired' USING ERRCODE='42501'; END IF;
 SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id;
 RETURN jsonb_build_object('session',to_jsonb(s),
 'config',(SELECT jsonb_build_object('id',m.id,'name',m.name,'provider',m.provider,'model',m.model,'base_url',m.base_url,
   'json_mode',m.json_mode,'key_ciphertext',m.key_ciphertext) FROM app.model_configs m WHERE m.id=s.model_config_id),
 'embedding_config',(SELECT to_jsonb(e) FROM app.embedding_configs e WHERE e.id=s.embedding_config_id),
 'indexes_ready',NOT EXISTS(SELECT 1 FROM app.interview_reference_sources src
   LEFT JOIN app.retrieval_indexes ri ON ri.id=src.index_id WHERE src.session_id=s.id
     AND (ri.id IS NULL OR ri.state<>'active')),
 'elapsed_seconds',COALESCE(EXTRACT(epoch FROM (clock_timestamp()-s.started_at)),0),
 'facts',(SELECT jsonb_build_object('asked',count(*),'main_questions',count(*) FILTER(WHERE kind='main'),
   'followups',count(*) FILTER(WHERE kind='follow_up'),'skipped',count(*) FILTER(WHERE status='skipped'),
   'answered',(SELECT count(*) FROM app.interview_answers a WHERE a.session_id=s.id),
   'evaluated',(SELECT count(*) FROM app.interview_evaluations e WHERE e.session_id=s.id)) FROM app.interview_items WHERE session_id=s.id),
 'candidates',COALESCE((SELECT jsonb_agg(jsonb_build_object('id',c.id,'question_id',c.question_id,
   'title',q.title,'question_version_id',c.question_version_id,'kind',q.question_kind,'topics',q.topic_labels,
   'valid',app.interview_candidate_valid(c.id,true)) ORDER BY c.ordinal) FROM app.interview_candidates c
   JOIN app.question_versions q ON q.id=c.question_version_id WHERE c.session_id=s.id),'[]'),
 'plan',COALESCE((SELECT jsonb_agg(to_jsonb(p) ORDER BY ordinal) FROM app.interview_plan_items p WHERE p.session_id=s.id),'[]'),
 'current_item',(SELECT to_jsonb(i) FROM app.interview_items i WHERE i.id=s.current_item_id),
 'answer',(SELECT to_jsonb(v) FROM app.interview_answers a JOIN app.interview_answer_versions v ON v.id=a.current_version_id
   WHERE a.item_id=s.current_item_id),
 'command',(SELECT to_jsonb(c) FROM app.interview_commands c WHERE c.session_id=s.id
   AND c.kind IN ('confirm','answer','skip') AND c.consumed_at IS NULL ORDER BY c.sequence_no LIMIT 1),
 'evaluations',COALESCE((SELECT jsonb_agg(to_jsonb(e)) FROM app.interview_evaluations e WHERE e.session_id=s.id),'[]'),
 'assessments',COALESCE((SELECT jsonb_agg(to_jsonb(a)) FROM app.interview_assessments a WHERE a.session_id=s.id),'[]'),
 'report',(SELECT to_jsonb(x) FROM app.interview_reports x WHERE x.session_id=s.id ORDER BY version_no DESC LIMIT 1),
 'history',COALESCE((SELECT jsonb_agg(jsonb_build_object('item_id',i.id,'prompt',i.prompt_text,'body',v.body) ORDER BY i.sequence_no)
   FROM app.interview_items i JOIN app.interview_answers a ON a.item_id=i.id
   JOIN app.interview_answer_versions v ON v.id=a.current_version_id WHERE i.session_id=s.id
     AND (i.id=(SELECT COALESCE(root_item_id,id) FROM app.interview_items WHERE id=s.current_item_id)
       OR i.root_item_id=(SELECT COALESCE(root_item_id,id) FROM app.interview_items WHERE id=s.current_item_id))),'[]'));
 END $$"""

INVOCATION = """CREATE FUNCTION app.interview_invocation(p_run uuid,p_lease uuid,p_op text,p_data jsonb)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE r app.interview_runs; s app.interview_sessions; a app.interview_invocations; n integer; BEGIN
 SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
 SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id FOR UPDATE;
 IF p_op='finish' THEN
   SELECT * INTO a FROM app.interview_invocations WHERE id=(p_data->>'id')::uuid AND run_id=r.id FOR UPDATE;
   IF a.id IS NULL OR a.execution_token IS DISTINCT FROM p_lease OR a.status NOT IN ('started','outcome_unknown')
     OR s.deleted_at IS NOT NULL THEN RETURN NULL; END IF;
   UPDATE app.interview_invocations SET status=p_data->>'status',result=p_data->'result',
     usage=COALESCE(p_data->'usage','{}'),error_code=p_data->>'error',finished_at=now() WHERE id=a.id RETURNING * INTO a;
   RETURN to_jsonb(a);
 END IF;
 IF NOT app.interview_run_valid(p_run,p_lease) THEN RAISE EXCEPTION 'Expired execution' USING ERRCODE='42501'; END IF;
 IF p_op='begin' THEN
   IF (r.stage='interview' AND s.status='completed') OR
      (r.stage='report' AND s.report_status IN ('ready','partial')) THEN
     RAISE EXCEPTION 'Terminal execution' USING ERRCODE='42501'; END IF;
   IF (r.stage='report' AND p_data->>'kind'<>'report') OR
      (r.stage='interview' AND p_data->>'kind'='report') OR length(p_data->>'step_key')>120
      THEN RAISE EXCEPTION 'Invocation stage mismatch' USING ERRCODE='42501'; END IF;
   IF NOT app.interview_references_valid(s.id) OR NOT EXISTS(SELECT 1 FROM app.model_configs m
     WHERE m.id=s.model_config_id AND m.row_version=s.config_version AND m.enabled AND m.deleted_at IS NULL)
     THEN RAISE EXCEPTION 'Input changed' USING ERRCODE='42501'; END IF;
   IF p_data->>'kind' IN ('evaluation','embedding') AND
     (p_data->>'step_key' IS DISTINCT FROM (p_data->>'kind')||':'||s.current_item_id::text
       OR NOT app.interview_item_valid(s.current_item_id))
     THEN RAISE EXCEPTION 'Evaluation input changed' USING ERRCODE='42501'; END IF;
   IF p_data->>'kind'='report' AND NOT app.interview_report_inputs_valid(s.id)
     THEN RAISE EXCEPTION 'Report input changed' USING ERRCODE='42501'; END IF;
   SELECT * INTO a FROM app.interview_invocations WHERE session_id=s.id AND step_key=p_data->>'step_key'
     AND input_hash=p_data->>'input_hash' ORDER BY attempt_no DESC LIMIT 1;
   IF a.id IS NOT NULL AND (a.status='succeeded' OR a.retry_revision>=s.retry_count) THEN RETURN to_jsonb(a); END IF;
   IF p_data->>'kind'='embedding' THEN
     IF NOT EXISTS(SELECT 1 FROM app.embedding_configs c WHERE c.id=s.embedding_config_id
       AND c.workspace_id=s.workspace_id AND c.owner_user_id=s.owner_user_id AND c.row_version=s.embedding_config_version
       AND c.enabled AND c.deleted_at IS NULL) THEN RAISE EXCEPTION 'Embedding changed' USING ERRCODE='42501'; END IF;
     IF (SELECT count(*) FROM app.interview_invocations WHERE session_id=s.id AND kind='embedding')
       >=s.question_limit*(1+s.followup_limit)+s.retry_count THEN
       RETURN jsonb_build_object('status','budget_exhausted'); END IF;
   ELSE
     IF s.call_count>=2+s.question_limit*(1+s.followup_limit)+s.retry_count THEN
       RETURN jsonb_build_object('status','budget_exhausted'); END IF;
     UPDATE app.interview_sessions SET call_count=call_count+1 WHERE id=s.id;
   END IF;
   n=COALESCE(a.attempt_no,0)+1;
   INSERT INTO app.interview_invocations(workspace_id,session_id,run_id,step_key,input_hash,attempt_no,retry_revision,
     kind,model_snapshot,status,execution_token) VALUES(s.workspace_id,s.id,r.id,p_data->>'step_key',p_data->>'input_hash',n,
     s.retry_count,p_data->>'kind',p_data->'model_snapshot','started',p_lease) RETURNING * INTO a;
   RETURN to_jsonb(a)||jsonb_build_object('fresh',true);
 END IF; RAISE EXCEPTION 'Invalid invocation operation'; END $$"""

# Concrete transitions, never arbitrary SQL or arbitrary table/column names.
STEP = """CREATE FUNCTION app.interview_worker_step(p_run uuid,p_lease uuid,p_op text,p_data jsonb)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE r app.interview_runs; s app.interview_sessions; p app.interview_plan_items; i app.interview_items;
 a app.interview_invocations; e app.interview_evaluations; z jsonb; d jsonb; b jsonb; aid uuid; eid uuid;
 root uuid; v uuid; cmd app.interview_commands; old app.interview_reports; BEGIN
 SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
 SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id FOR UPDATE;
 IF NOT app.interview_run_valid(p_run,p_lease) THEN RAISE EXCEPTION 'Expired execution' USING ERRCODE='42501'; END IF;
 IF ((r.stage='interview' AND s.status='completed') OR
     (r.stage='report' AND s.report_status IN ('ready','partial'))) AND p_op<>'done' THEN
   RAISE EXCEPTION 'Terminal execution may only release lease' USING ERRCODE='42501'; END IF;
 IF (r.stage='report' AND p_op NOT IN ('report','done','block','park','yield'))
    OR (r.stage='interview' AND p_op='report') THEN
   RAISE EXCEPTION 'Wrong workflow stage' USING ERRCODE='42501'; END IF;
 IF p_op='park' OR p_op='yield' THEN
   UPDATE app.interview_runs SET status=CASE WHEN p_op='yield' THEN 'queued' ELSE 'parked' END,
     lease_token=NULL,lease_until=NULL WHERE id=r.id; RETURN 'true';
 ELSIF p_op='block' THEN
   UPDATE app.interview_sessions SET status=CASE WHEN r.stage='interview' THEN 'blocked' ELSE status END,
     report_status=CASE WHEN r.stage='report' THEN 'failed' ELSE report_status END,
     error_code=p_data->>'error',blocked_stage=p_data->>'stage' WHERE id=s.id;
   UPDATE app.interview_runs SET status='blocked',error_code=p_data->>'error' WHERE id=r.id;
   RETURN 'true';
 ELSIF p_op='consume' THEN
   SELECT * INTO cmd FROM app.interview_commands WHERE id=(p_data->>'id')::uuid AND session_id=s.id;
   IF cmd.id IS NULL OR cmd.kind NOT IN ('confirm','answer','skip')
      THEN RAISE EXCEPTION 'Wrong command'; END IF;
   UPDATE app.interview_commands SET consumed_at=COALESCE(consumed_at,now()) WHERE id=cmd.id;
   RETURN to_jsonb(cmd);
 ELSIF p_op='plan' THEN
   IF EXISTS(SELECT 1 FROM app.interview_plan_items WHERE session_id=s.id) THEN RETURN 'true'; END IF;
   IF jsonb_array_length(p_data->'items')<>s.question_limit THEN RAISE EXCEPTION 'Wrong plan length'; END IF;
   FOR z IN SELECT value FROM jsonb_array_elements(p_data->'items') AS t(value) LOOP
     IF NOT EXISTS(SELECT 1 FROM app.interview_candidates WHERE id=(z->>'candidate_id')::uuid AND session_id=s.id)
       OR NOT app.interview_candidate_valid((z->>'candidate_id')::uuid,true) THEN RAISE EXCEPTION 'Invalid candidate'; END IF;
     INSERT INTO app.interview_plan_items(workspace_id,session_id,ordinal,candidate_id,depth,reason)
       VALUES(s.workspace_id,s.id,(SELECT count(*)+1 FROM app.interview_plan_items WHERE session_id=s.id),
       (z->>'candidate_id')::uuid,z->>'depth',z->>'reason');
   END LOOP;
   UPDATE app.interview_sessions SET status='awaiting_confirmation',plan_hash=p_data->>'hash',
     plan_origin=p_data->>'origin' WHERE id=s.id;
   PERFORM app.interview_event(s.id,'plan_ready'); RETURN 'true';
 ELSIF p_op='ask' OR p_op='follow' THEN
   SELECT * INTO i FROM app.interview_items WHERE session_id=s.id AND step_key=p_data->>'step_key';
   IF i.id IS NOT NULL THEN RETURN to_jsonb(i); END IF;
   IF p_op='ask' THEN
     SELECT * INTO p FROM app.interview_plan_items WHERE session_id=s.id AND state='selected' ORDER BY ordinal LIMIT 1;
     IF p.id IS NULL THEN RETURN NULL; END IF;
     IF NOT app.interview_candidate_valid(p.candidate_id,true) THEN RAISE EXCEPTION 'Candidate changed' USING ERRCODE='42501'; END IF;
     SELECT question_id,question_version_id INTO aid,eid FROM app.interview_candidates WHERE id=p.candidate_id;
   ELSE
     SELECT * INTO i FROM app.interview_items WHERE id=s.current_item_id;
     root=COALESCE(i.root_item_id,i.id);
     SELECT * INTO p FROM app.interview_plan_items WHERE id=i.plan_item_id;
     IF NOT app.interview_candidate_valid(p.candidate_id,true) OR
       (SELECT count(*) FROM app.interview_items WHERE root_item_id=root)>=s.followup_limit THEN RETURN NULL; END IF;
     SELECT * INTO e FROM app.interview_evaluations WHERE item_id=i.id;
     IF e.action IS DISTINCT FROM 'follow_up' OR e.follow_up<>p_data->>'text' THEN RETURN NULL; END IF;
     IF EXISTS(SELECT 1 FROM app.interview_items WHERE session_id=s.id AND prompt_hash=p_data->>'hash') THEN RETURN NULL; END IF;
     aid=i.question_id; eid=i.question_version_id;
   END IF;
   INSERT INTO app.interview_items(workspace_id,session_id,sequence_no,kind,parent_item_id,root_item_id,plan_item_id,
     question_id,question_version_id,prompt_text,prompt_hash,depth,step_key)
     VALUES(s.workspace_id,s.id,s.next_item_seq,CASE WHEN p_op='ask' THEN 'main' ELSE 'follow_up' END,
       CASE WHEN p_op='follow' THEN i.id END,root,p.id,aid,eid,
       CASE WHEN p_op='ask' THEN (SELECT title FROM app.question_versions WHERE id=eid) ELSE p_data->>'text' END,
       p_data->>'hash',p.depth,p_data->>'step_key') RETURNING * INTO i;
   UPDATE app.interview_plan_items SET state='asked' WHERE id=p.id;
   UPDATE app.interview_sessions SET current_item_id=i.id,next_item_seq=next_item_seq+1,status='waiting_user',
     started_at=COALESCE(started_at,now()) WHERE id=s.id;
   PERFORM app.interview_event(s.id,'question_ready'); RETURN to_jsonb(i);
 ELSIF p_op='covered' THEN
   UPDATE app.interview_plan_items SET state=CASE WHEN p_data->>'skipped'='true' THEN 'skipped' ELSE 'covered' END
     WHERE id=(SELECT plan_item_id FROM app.interview_items WHERE id=s.current_item_id);
   UPDATE app.interview_items SET status='closed' WHERE id=s.current_item_id AND status='answered';
   RETURN 'true';
 ELSIF p_op='evaluation' THEN
   SELECT * INTO e FROM app.interview_evaluations WHERE item_id=s.current_item_id;
   IF e.id IS NOT NULL THEN RETURN to_jsonb(e); END IF;
   SELECT * INTO a FROM app.interview_invocations WHERE id=(p_data->>'invocation_id')::uuid AND session_id=s.id AND status='succeeded';
   IF a.id IS NULL OR a.kind<>'evaluation' OR a.step_key<>'evaluation:'||s.current_item_id::text
     THEN RAISE EXCEPTION 'No validated result'; END IF;
   IF NOT app.interview_item_valid(s.current_item_id) OR NOT app.interview_references_valid(s.id) THEN
     RAISE EXCEPTION 'Removed evidence' USING ERRCODE='42501'; END IF;
   SELECT current_version_id INTO v FROM app.interview_answers WHERE item_id=s.current_item_id;
   INSERT INTO app.interview_evaluations(workspace_id,session_id,item_id,answer_version_id,invocation_id,bundle_id,
     rubric_version,limitations,action,follow_up) VALUES(s.workspace_id,s.id,s.current_item_id,v,a.id,
     (SELECT id FROM app.interview_evidence_bundles WHERE item_id=s.current_item_id),s.rubric_version,
     COALESCE(a.result->>'limitations',''),a.result->>'suggested_action',COALESCE(a.result->>'follow_up','')) RETURNING * INTO e;
   FOR d IN SELECT * FROM jsonb_array_elements(a.result->'assessments') LOOP
     INSERT INTO app.interview_assessments(workspace_id,session_id,evaluation_id,dimension,state,score,rationale,uncertainty)
       VALUES(s.workspace_id,s.id,e.id,d->>'dimension',d->>'state',(d->>'score')::integer,d->>'rationale',
       d->>'uncertainty') RETURNING id INTO aid;
     FOR b IN SELECT * FROM jsonb_array_elements(d->'answer_evidence') LOOP
       IF b->>'kind'='quote' AND (b->>'quote' IS DISTINCT FROM (SELECT substring(body FROM (b->>'start')::integer+1
         FOR (b->>'end')::integer-(b->>'start')::integer) FROM app.interview_answer_versions WHERE id=v))
         THEN RAISE EXCEPTION 'Invalid answer quote'; END IF;
       INSERT INTO app.interview_assessment_evidence(workspace_id,session_id,assessment_id,answer_version_id,kind,char_start,char_end,quote)
         VALUES(s.workspace_id,s.id,aid,v,b->>'kind',(b->>'start')::integer,(b->>'end')::integer,COALESCE(b->>'quote',''));
     END LOOP;
     FOR b IN SELECT * FROM jsonb_array_elements(d->'references') LOOP
       SELECT id INTO eid FROM app.interview_evidence_chunks WHERE bundle_id=e.bundle_id AND label=b#>>'{}';
       IF eid IS NULL THEN RAISE EXCEPTION 'Invalid reference label'; END IF;
       INSERT INTO app.interview_assessment_references(workspace_id,session_id,assessment_id,evidence_id)
         VALUES(s.workspace_id,s.id,aid,eid);
     END LOOP;
   END LOOP;
   PERFORM app.interview_event(s.id,'evaluation_saved'); RETURN to_jsonb(e);
 ELSIF p_op='close' THEN
   IF COALESCE(p_data->>'reason','question_limit') NOT IN ('question_limit','time_limit','model_finish')
     THEN RAISE EXCEPTION 'Invalid end reason'; END IF;
   UPDATE app.interview_sessions SET status='completed',finished_at=now(),end_reason=COALESCE(p_data->>'reason','question_limit'),
     current_item_id=NULL,report_status='queued' WHERE id=s.id;
   INSERT INTO app.interview_runs(workspace_id,session_id,stage) VALUES(s.workspace_id,s.id,'report')
     ON CONFLICT(workspace_id,session_id,stage) DO UPDATE SET status='queued';
   RETURN 'true';
 ELSIF p_op='done' THEN
   UPDATE app.interview_runs SET status='done',lease_token=NULL,lease_until=NULL WHERE id=r.id;
   RETURN 'true';
 ELSIF p_op='bundle' THEN
   IF NOT app.interview_item_valid(s.current_item_id) OR NOT app.interview_references_valid(s.id)
     THEN RAISE EXCEPTION 'Evidence removed' USING ERRCODE='42501'; END IF;
   SELECT id INTO eid FROM app.interview_evidence_bundles WHERE item_id=s.current_item_id;
   IF eid IS NOT NULL THEN RETURN to_jsonb(eid); END IF;
   IF jsonb_array_length(p_data->'evidence')>8 OR
     (SELECT COALESCE(sum(length(x->>'body')),0) FROM jsonb_array_elements(p_data->'evidence') x)>12000
     THEN RAISE EXCEPTION 'Evidence budget'; END IF;
   INSERT INTO app.interview_evidence_bundles(workspace_id,session_id,item_id,query_hash,
     effective_strategy,fallback_reason,retrieval_version)
     VALUES(s.workspace_id,s.id,s.current_item_id,p_data->>'hash',p_data->>'strategy',
       p_data->>'fallback','interview_retrieval_v1') RETURNING id INTO eid;
   FOR z IN SELECT value FROM jsonb_array_elements(p_data->'evidence') AS t(value) LOOP
     IF NOT EXISTS(SELECT 1 FROM app.retrieval_chunks c JOIN app.document_segments seg ON seg.id=c.document_segment_id
       JOIN app.interview_reference_sources src ON src.document_version_id=seg.document_version_id
       WHERE src.session_id=s.id AND c.id=(z->>'chunk_id')::uuid AND c.workspace_id=s.workspace_id
         AND c.body=z->>'body' AND src.document_version_id=(z->>'document_version_id')::uuid
         AND c.invalidated_at IS NULL) THEN RAISE EXCEPTION 'Chunk scope mismatch'; END IF;
     INSERT INTO app.interview_evidence_chunks(workspace_id,session_id,bundle_id,chunk_id,document_version_id,label,ordinal,score)
       VALUES(s.workspace_id,s.id,eid,(z->>'chunk_id')::uuid,(z->>'document_version_id')::uuid,z->>'label',
         (SELECT count(*)+1 FROM app.interview_evidence_chunks WHERE bundle_id=eid),(z->>'score')::double precision);
   END LOOP;
   RETURN to_jsonb(eid);
 ELSIF p_op='report' THEN
   IF NOT app.interview_report_inputs_valid(s.id) THEN
     RAISE EXCEPTION 'Report evidence removed' USING ERRCODE='42501'; END IF;
   SELECT * INTO old FROM app.interview_reports WHERE session_id=s.id ORDER BY version_no DESC LIMIT 1;
   IF old.id IS NOT NULL AND old.result IS NOT NULL THEN RETURN to_jsonb(old); END IF;
   IF p_data->>'invocation_id' IS NOT NULL THEN
     SELECT * INTO a FROM app.interview_invocations WHERE id=(p_data->>'invocation_id')::uuid AND session_id=s.id AND status='succeeded';
     IF a.id IS NULL OR a.kind<>'report' THEN RAISE EXCEPTION 'No report result'; END IF;
   END IF;
   INSERT INTO app.interview_reports(workspace_id,session_id,version_no,cutoff_at,summary,result,invocation_id,input_hash)
     VALUES(s.workspace_id,s.id,COALESCE(old.version_no,0)+1,s.finished_at,p_data->'summary',a.result,a.id,p_data->>'hash')
     RETURNING * INTO old;
   INSERT INTO app.interview_report_evaluations(workspace_id,session_id,report_id,evaluation_id)
     SELECT s.workspace_id,s.id,old.id,id FROM app.interview_evaluations WHERE session_id=s.id AND created_at<=s.finished_at;
   UPDATE app.interview_sessions SET report_status=CASE WHEN a.id IS NULL THEN 'partial' ELSE 'ready' END WHERE id=s.id;
   RETURN to_jsonb(old);
 END IF; RAISE EXCEPTION 'Unknown interview action'; END $$"""

RETRIEVE = """CREATE FUNCTION app.interview_retrieve(p_run uuid,p_lease uuid,p_item uuid,p_query text,p_vector text)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE r app.interview_runs; s app.interview_sessions; b app.interview_evidence_bundles; e jsonb; BEGIN
 SELECT * INTO r FROM app.interview_runs WHERE id=p_run;
 SELECT * INTO s FROM app.interview_sessions WHERE id=r.session_id;
 IF NOT app.interview_run_valid(p_run,p_lease) OR p_item IS DISTINCT FROM s.current_item_id
   OR NOT app.interview_item_valid(p_item) OR NOT app.interview_references_valid(s.id)
   THEN RAISE EXCEPTION 'Evidence scope invalid' USING ERRCODE='42501'; END IF;
 SELECT * INTO b FROM app.interview_evidence_bundles WHERE item_id=p_item;
 IF b.id IS NOT NULL THEN
   RETURN jsonb_build_object('bundle',to_jsonb(b),'evidence',COALESCE((SELECT jsonb_agg(
     jsonb_build_object('id',x.id,'label',x.label,'chunk_id',x.chunk_id,'body',c.body,'document_version_id',x.document_version_id)
       ORDER BY x.ordinal)
     FROM app.interview_evidence_chunks x JOIN app.retrieval_chunks c ON c.id=x.chunk_id WHERE x.bundle_id=b.id),'[]'));
 END IF;
 IF p_vector IS NOT NULL AND (NOT EXISTS(
   SELECT 1 FROM app.embedding_configs ec WHERE ec.id=s.embedding_config_id
     AND ec.row_version=s.embedding_config_version AND ec.enabled AND ec.deleted_at IS NULL
     AND public.vector_dims(p_vector::public.vector)=ec.dimensions)
   OR EXISTS(SELECT 1 FROM app.interview_reference_sources src
     LEFT JOIN app.retrieval_indexes ri ON ri.id=src.index_id
     LEFT JOIN app.embedding_configs ec ON ec.id=s.embedding_config_id
     WHERE src.session_id=s.id AND (ri.id IS NULL OR ri.state<>'active'
       OR ri.embedding_space_id IS DISTINCT FROM ec.embedding_space_id))) THEN
   RAISE EXCEPTION 'Vector space unavailable' USING ERRCODE='42501'; END IF;
 RETURN jsonb_build_object('keyword',COALESCE((SELECT jsonb_agg(to_jsonb(a)) FROM (
   SELECT c.id AS chunk_id,c.body,c.content_hash,c.ordinal,v.id AS document_version_id,v.document_id,
     v.title_snapshot AS title,ts_rank_cd(c.search_terms,to_tsquery('simple',p_query)) AS score
   FROM app.interview_reference_sources src JOIN app.document_versions v ON v.id=src.document_version_id
   JOIN app.document_segments seg ON seg.document_version_id=v.id
   JOIN app.retrieval_chunks c ON c.document_segment_id=seg.id
   WHERE src.session_id=s.id AND c.invalidated_at IS NULL AND c.search_terms @@ to_tsquery('simple',p_query)
   ORDER BY score DESC,c.id LIMIT 40) a),'[]'),
   'vector',CASE WHEN p_vector IS NULL THEN '[]'::jsonb ELSE COALESCE((SELECT jsonb_agg(to_jsonb(a)) FROM (
     SELECT c.id AS chunk_id,c.body,c.content_hash,c.ordinal,src.document_version_id,src.document_id,
       v.title_snapshot AS title,1-(ce.embedding OPERATOR(public.<=>) p_vector::public.vector) AS score
     FROM app.interview_reference_sources src JOIN app.retrieval_index_items ix ON ix.index_id=src.index_id
     JOIN app.retrieval_indexes ri ON ri.id=ix.index_id
     JOIN app.chunk_embeddings ce ON ce.chunk_id=ix.chunk_id AND ce.workspace_id=src.workspace_id
       AND ce.embedding_space_id=ri.embedding_space_id
     JOIN app.retrieval_chunks c ON c.id=ce.chunk_id JOIN app.document_versions v ON v.id=src.document_version_id
     WHERE src.session_id=s.id AND c.invalidated_at IS NULL AND ri.state='active'
     ORDER BY ce.embedding OPERATOR(public.<=>) p_vector::public.vector,c.id LIMIT 40
     ) a),'[]') END); END $$"""


def downgrade():
    raise RuntimeError("Destructive downgrade disabled; use reviewed restore/forward migration.")
