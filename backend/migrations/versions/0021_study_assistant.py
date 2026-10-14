"""Private version-pinned study conversations and single-attempt model jobs."""
from alembic import op

revision = "0021_study_assistant"
down_revision = "0020_learning_guards"
branch_labels = None
depends_on = None

IDENTITY = """id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
 owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
 UNIQUE(workspace_id,owner_user_id,id)"""


def fn(signature, sql, roles=()):
    if "LANGUAGE plpgsql" in sql:
        sql = sql.replace(" AS $$", " AS $$\n#variable_conflict use_column\n", 1)
    op.execute(sql)
    op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
    op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    for role in roles:
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO {role}")


def upgrade():
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    op.execute(f"""CREATE TABLE app.study_threads ({IDENTITY},
      question_id uuid NOT NULL,question_version_id uuid NOT NULL,
      anchor_kind text NOT NULL CHECK(anchor_kind IN
        ('question_title','answer_section','question_whole','answer_section_whole')),
      answer_version_id uuid,answer_section_id uuid,answer_revision bigint,
      start_cp integer,end_cp integer,selected_text text NOT NULL,context_text text NOT NULL,
      source_hash text NOT NULL CHECK(source_hash ~ '^[0-9a-f]{{64}}$'),
      status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','blocked','deleted')),
      last_sequence integer NOT NULL DEFAULT 0 CHECK(last_sequence BETWEEN 0 AND 12),
      deleted_at timestamptz,
      UNIQUE(workspace_id,owner_user_id,question_id,id),
      FOREIGN KEY(workspace_id,question_id,question_version_id)
        REFERENCES app.question_versions(workspace_id,question_id,id),
      FOREIGN KEY(workspace_id,workspace_id,question_id,answer_version_id)
        REFERENCES app.answer_versions(workspace_id,question_workspace_id,question_id,id),
      FOREIGN KEY(workspace_id,answer_version_id,answer_section_id)
        REFERENCES app.answer_sections(workspace_id,answer_version_id,id),
      CHECK((anchor_kind LIKE 'answer%')=(answer_version_id IS NOT NULL AND answer_section_id IS NOT NULL)),
      CHECK((answer_version_id IS NULL)=(answer_section_id IS NULL)),
      CHECK((start_cp IS NULL AND end_cp IS NULL AND anchor_kind LIKE '%whole') OR
        (anchor_kind NOT LIKE '%whole' AND start_cp>=0 AND end_cp>start_cp AND end_cp-start_cp<=600)),
      CHECK(length(selected_text)<=6000 AND length(context_text)<=6000),
      CHECK((status='deleted')=(deleted_at IS NOT NULL)))""")
    op.execute(f"""CREATE TABLE app.study_messages ({IDENTITY},
      thread_id uuid NOT NULL,question_id uuid NOT NULL,sequence_no integer NOT NULL,
      role text NOT NULL CHECK(role IN ('user','assistant')),
      body text NOT NULL DEFAULT '' CHECK(length(body)<=1200),
      result jsonb,job_id uuid,parent_message_id uuid,
      UNIQUE(workspace_id,owner_user_id,thread_id,id),
      UNIQUE(workspace_id,owner_user_id,question_id,id),
      UNIQUE(thread_id,sequence_no),
      FOREIGN KEY(workspace_id,owner_user_id,question_id,thread_id)
        REFERENCES app.study_threads(workspace_id,owner_user_id,question_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,parent_message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,thread_id,id),
      CHECK((role='assistant')=(job_id IS NOT NULL)),
      CHECK(result IS NULL OR octet_length(result::text)<=40000))""")
    op.execute(f"""CREATE TABLE app.study_previews ({IDENTITY},
      thread_id uuid NOT NULL,thread_version bigint NOT NULL,
      question text NOT NULL CHECK(length(btrim(question)) BETWEEN 1 AND 1200),
      intent text NOT NULL CHECK(intent IN ('explain','example','compare','custom')),
      mode text NOT NULL CHECK(mode IN ('grounded','general')),
      model_config_id uuid NOT NULL,model_config_version bigint NOT NULL,
      query text NOT NULL,sources jsonb NOT NULL DEFAULT '[]',
      history jsonb NOT NULL DEFAULT '[]' CHECK(octet_length(history::text)<=90000),
      context_hash text NOT NULL,preview_hash text NOT NULL,
      expires_at timestamptz NOT NULL DEFAULT now()+interval '30 minutes',
      consumed_job_id uuid,retry_job_id uuid,parent_message_id uuid,
      FOREIGN KEY(workspace_id,owner_user_id,thread_id)
        REFERENCES app.study_threads(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,parent_message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,thread_id,id),
      CHECK(jsonb_typeof(sources)='array' AND jsonb_array_length(sources)<=10),
      CHECK(jsonb_typeof(history)='array' AND jsonb_array_length(history)<=12),
      CHECK(context_hash ~ '^[0-9a-f]{{64}}$' AND preview_hash ~ '^[0-9a-f]{{64}}$'),
      UNIQUE(workspace_id,owner_user_id,thread_id,id))""")
    op.execute(f"""CREATE TABLE app.study_evidence ({IDENTITY},
      thread_id uuid NOT NULL,preview_id uuid NOT NULL,
      label text NOT NULL CHECK(label ~ '^E[1-6]$'),
      document_id uuid NOT NULL,document_version_id uuid NOT NULL,chunk_id uuid NOT NULL,
      body text NOT NULL,content_hash text NOT NULL,source_char_start integer NOT NULL,
      source_char_end integer NOT NULL,title text NOT NULL,version_no integer NOT NULL,metadata jsonb NOT NULL,
      UNIQUE(preview_id,label),UNIQUE(workspace_id,owner_user_id,thread_id,preview_id,label),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,preview_id)
        REFERENCES app.study_previews(workspace_id,owner_user_id,thread_id,id),
      FOREIGN KEY(workspace_id,document_id,document_version_id)
        REFERENCES app.document_versions(workspace_id,document_id,id),
      FOREIGN KEY(workspace_id,chunk_id,content_hash)
        REFERENCES app.retrieval_chunks(workspace_id,id,content_hash),
      CHECK(length(body)<=8000 AND source_char_start>=0 AND source_char_end>source_char_start))""")
    op.execute(f"""CREATE TABLE app.study_jobs ({IDENTITY},
      thread_id uuid NOT NULL,preview_id uuid NOT NULL,user_message_id uuid NOT NULL,
      model_config_id uuid NOT NULL,model_config_version bigint NOT NULL,
      provider text NOT NULL,model text NOT NULL,model_name text NOT NULL,
      status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','running','publishing','succeeded','insufficient_evidence','failed',
         'cancelled','context_invalid','outcome_unknown')),
      lease_token uuid,lease_until timestamptz,request_started_at timestamptz,
      supersedes_job_id uuid,result jsonb,usage jsonb NOT NULL DEFAULT '{{}}',
      error_code text,assistant_message_id uuid,completed_at timestamptz,
      prompt_version text NOT NULL DEFAULT 'study_v1',schema_version integer NOT NULL DEFAULT 1,
      context_version text NOT NULL DEFAULT 'study_context_v1',
      FOREIGN KEY(workspace_id,owner_user_id,thread_id)
        REFERENCES app.study_threads(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,preview_id)
        REFERENCES app.study_previews(workspace_id,owner_user_id,thread_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,user_message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,thread_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,assistant_message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,thread_id,id),
      FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
      UNIQUE(preview_id),UNIQUE(workspace_id,owner_user_id,thread_id,id),
      CHECK(result IS NULL OR octet_length(result::text)<=40000),
      CHECK(jsonb_typeof(usage)='object' AND octet_length(usage::text)<=4096))""")
    op.execute("""ALTER TABLE app.study_jobs ADD FOREIGN KEY(workspace_id,owner_user_id,thread_id,supersedes_job_id)
      REFERENCES app.study_jobs(workspace_id,owner_user_id,thread_id,id);
      ALTER TABLE app.study_previews
        ADD FOREIGN KEY(workspace_id,owner_user_id,thread_id,consumed_job_id)
          REFERENCES app.study_jobs(workspace_id,owner_user_id,thread_id,id),
        ADD FOREIGN KEY(workspace_id,owner_user_id,thread_id,retry_job_id)
          REFERENCES app.study_jobs(workspace_id,owner_user_id,thread_id,id);
      ALTER TABLE app.study_messages ADD FOREIGN KEY(workspace_id,owner_user_id,thread_id,job_id)
        REFERENCES app.study_jobs(workspace_id,owner_user_id,thread_id,id);
      CREATE UNIQUE INDEX one_study_job ON app.study_jobs(thread_id)
        WHERE status IN ('queued','running','publishing');
      CREATE UNIQUE INDEX one_study_answer ON app.study_messages(job_id) WHERE role='assistant';
      CREATE INDEX study_queue ON app.study_jobs(status,created_at,id);
      CREATE INDEX study_recent ON app.study_threads(workspace_id,owner_user_id,question_id,created_at DESC,id);
      CREATE INDEX study_dependency ON app.study_evidence(document_id,thread_id);
      CREATE INDEX study_preview_expiry ON app.study_previews(owner_user_id,expires_at);
      CREATE INDEX study_job_owner ON app.study_jobs(owner_user_id,request_started_at)""")
    op.execute(f"""CREATE TABLE app.study_message_citations ({IDENTITY},
      thread_id uuid NOT NULL,message_id uuid NOT NULL,preview_id uuid NOT NULL,
      section_index integer NOT NULL CHECK(section_index BETWEEN 0 AND 5),label text NOT NULL,
      UNIQUE(message_id,section_index,label),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,thread_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id,preview_id,label)
        REFERENCES app.study_evidence(workspace_id,owner_user_id,thread_id,preview_id,label))""")
    op.execute(f"""CREATE TABLE app.study_commands ({IDENTITY},
      operation text NOT NULL,request_key uuid NOT NULL,payload_hash text NOT NULL,
      resource_id uuid NOT NULL,thread_id uuid,note_id uuid,job_id uuid,preview_id uuid,
      UNIQUE(workspace_id,owner_user_id,request_key),
      CHECK(operation IN ('thread','preview','send','retry','cancel','note','delete','independent')),
      CHECK(payload_hash ~ '^[0-9a-f]{{64}}$'),
      FOREIGN KEY(workspace_id,owner_user_id,thread_id) REFERENCES app.study_threads(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,note_id) REFERENCES app.learning_notes(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.study_jobs(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,preview_id) REFERENCES app.study_previews(workspace_id,owner_user_id,id))""")
    op.execute("""ALTER TABLE app.learning_notes ADD source_study_message_id uuid,
      ADD source_mode text NOT NULL DEFAULT 'independent' CHECK(source_mode IN ('linked','independent')),
      ADD FOREIGN KEY(workspace_id,owner_user_id,question_id,source_study_message_id)
        REFERENCES app.study_messages(workspace_id,owner_user_id,question_id,id),
      ADD CHECK(source_mode='independent' OR source_study_message_id IS NOT NULL);
      CREATE UNIQUE INDEX one_study_export ON app.learning_notes(source_study_message_id)
        WHERE source_study_message_id IS NOT NULL""")
    for table in ("study_threads", "study_messages", "study_previews", "study_evidence",
                  "study_jobs", "study_message_citations", "study_commands"):
        op.execute(f"""ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY;
          ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY;
          REVOKE ALL ON app.{table} FROM PUBLIC,interviewflow_app,interviewflow_worker;
          GRANT SELECT,INSERT,UPDATE,DELETE ON app.{table} TO interviewflow_auth_executor;
          CREATE POLICY study_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true);
          GRANT SELECT ON app.{table} TO interviewflow_app;
          CREATE TRIGGER bump_version BEFORE UPDATE ON app.{table}
            FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")
    install_visibility()
    fn("study_write(text,uuid,jsonb,uuid,text)", WRITE, ("interviewflow_app",))
    fn("study_manage(uuid)", MANAGE, ("interviewflow_app",))
    fn("study_job_meta(uuid)", JOB_META, ("interviewflow_app",))
    fn("study_unavailable()", UNAVAILABLE, ("interviewflow_app",))
    fn("study_impact(uuid)", IMPACT, ("interviewflow_app",))
    fn("study_result_valid(jsonb,text,uuid)", RESULT_VALID)
    for sig, body in WORKER.items():
        fn(sig, body, ("interviewflow_worker",))
    fn("study_sweep()", SWEEP, ("interviewflow_worker",))
    install_lifecycle()
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")


def install_visibility():
    fn("study_sources_valid(jsonb,uuid,uuid,boolean)", """CREATE FUNCTION app.study_sources_valid(
      p_sources jsonb,p_w uuid,p_u uuid,p_current boolean) RETURNS boolean LANGUAGE sql STABLE
      SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT jsonb_typeof(p_sources)='array' AND NOT EXISTS(
        SELECT 1 FROM jsonb_array_elements(p_sources) x
        LEFT JOIN app.documents d ON d.id=(x->>'document_id')::uuid AND d.workspace_id=p_w
        LEFT JOIN app.document_versions v ON v.id=(x->>'document_version_id')::uuid
          AND v.document_id=d.id AND v.workspace_id=p_w
        WHERE d.id IS NULL OR v.id IS NULL OR d.owner_user_id<>p_u
          OR d.document_kind<>'technical_reference' OR d.deleted_at IS NOT NULL
          OR d.license_state='revoked' OR d.publication_state='withdrawn' OR v.content_status<>'available'
          OR (p_current AND d.current_version_id<>v.id)) $$""")
    fn("study_thread_valid(uuid,boolean)", """CREATE FUNCTION app.study_thread_valid(p_id uuid,p_current boolean)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.study_threads t
        JOIN app.questions q ON q.id=t.question_id AND q.workspace_id=t.workspace_id AND q.owner_user_id=t.owner_user_id
        JOIN app.app_users u ON u.id=t.owner_user_id AND u.status='active'
        JOIN app.workspaces w ON w.id=t.workspace_id AND w.owner_user_id=u.id AND w.status='active' AND w.kind='personal'
        JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.status='active' AND m.role='owner'
        WHERE t.id=p_id AND t.status='active' AND q.status='approved' AND q.deleted_at IS NULL
          AND (NOT p_current OR q.current_version_id=t.question_version_id)
          AND EXISTS(SELECT 1 FROM app.occurrence_question_links l
            JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.workspace_id=w.id
              AND o.review_state='approved' AND o.invalidated_at IS NULL
            JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.workspace_id=w.id AND j.owner_user_id=u.id AND j.status='approved'
            JOIN app.documents d ON d.id=j.document_id AND d.deleted_at IS NULL AND d.current_version_id=j.document_version_id
              AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
            JOIN app.document_versions v ON v.id=j.document_version_id AND v.content_status='available'
            WHERE l.question_id=q.id AND l.question_workspace_id=w.id AND l.workspace_id=w.id AND l.status='accepted' AND l.valid_to IS NULL)
          AND (t.answer_version_id IS NULL OR EXISTS(
            SELECT 1 FROM app.answer_versions a JOIN app.answer_sets s ON s.id=a.answer_set_id
              WHERE a.id=t.answer_version_id AND a.question_id=t.question_id AND a.review_state<>'withdrawn'
                AND a.question_version_id=t.question_version_id AND app.answer_dependencies(a.generation_job_id,false)
                AND (NOT p_current OR s.row_version=t.answer_revision)))
          AND NOT EXISTS(SELECT 1 FROM app.study_previews p WHERE p.thread_id=t.id AND p.consumed_job_id IS NOT NULL
            AND NOT app.study_sources_valid(p.sources,w.id,u.id,false))) $$""")
    fn("study_visible(uuid)", """CREATE FUNCTION app.study_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.study_threads WHERE id=p_id
        AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())
        AND app.study_thread_valid(p_id,false) $$""", ("interviewflow_app",))
    fn("study_preview_valid(uuid,boolean)", """CREATE FUNCTION app.study_preview_valid(p_id uuid,p_current boolean)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.study_previews p JOIN app.study_threads t ON t.id=p.thread_id
        WHERE p.id=p_id AND app.study_thread_valid(t.id,p_current)
          AND app.study_sources_valid(p.sources,p.workspace_id,p.owner_user_id,p_current)
          AND NOT EXISTS(SELECT 1 FROM app.study_evidence e
            JOIN app.retrieval_chunks r ON r.id=e.chunk_id JOIN app.document_segments s ON s.id=r.document_segment_id
            WHERE e.preview_id=p.id AND (r.invalidated_at IS NOT NULL OR r.body<>e.body
              OR r.content_hash<>e.content_hash OR s.document_version_id<>e.document_version_id))) $$""")
    fn("study_preview_visible(uuid)", """CREATE FUNCTION app.study_preview_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.study_previews WHERE id=p_id AND workspace_id=app.request_workspace_id()
        AND owner_user_id=app.request_user_id()) AND app.study_preview_valid(p_id,false) $$""", ("interviewflow_app",))
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    for table in ("study_threads", "study_messages", "study_evidence", "study_message_citations"):
        thread = "id" if table == "study_threads" else "thread_id"
        evidence_guard = " AND app.study_preview_visible(preview_id)" if table in ("study_evidence", "study_message_citations") else ""
        op.execute(f"CREATE POLICY study_read ON app.{table} FOR SELECT TO interviewflow_app USING({owner} AND app.study_visible({thread}){evidence_guard})")
    for table in ("study_jobs", "study_previews"):
        preview = "preview_id" if table == "study_jobs" else "id"
        op.execute(f"""CREATE POLICY study_read ON app.{table} FOR SELECT TO interviewflow_app
          USING({owner} AND app.study_visible(thread_id) AND app.study_preview_visible({preview}))""")
    op.execute(f"CREATE POLICY study_read ON app.study_commands FOR SELECT TO interviewflow_app USING({owner})")
    fn("study_note_visible(uuid)", """CREATE FUNCTION app.study_note_visible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.learning_notes n LEFT JOIN app.study_messages m ON m.id=n.source_study_message_id
        WHERE n.id=p_id AND (n.source_mode='independent' OR
          (m.role='assistant' AND m.result IS NOT NULL AND app.study_visible(m.thread_id)))) $$""", ("interviewflow_app",))
    op.execute("""DROP POLICY learning_read ON app.learning_notes;
      CREATE POLICY learning_read ON app.learning_notes FOR SELECT TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()
        AND deleted_at IS NULL AND app.learning_question_visible(question_id)
        AND (answer_version_id IS NULL OR app.answer_visible(answer_version_id))
        AND app.study_note_visible(id))""")


WORKER = {
    "claim_study()": """CREATE FUNCTION app.claim_study() RETURNS jsonb LANGUAGE plpgsql
 SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE candidate app.study_jobs; j app.study_jobs;
 BEGIN
 SELECT * INTO candidate FROM app.study_jobs WHERE status IN ('queued','publishing')
   ORDER BY CASE WHEN status='publishing' THEN 0 ELSE 1 END,
     COALESCE((SELECT max(request_started_at) FROM app.study_jobs recent WHERE recent.owner_user_id=study_jobs.owner_user_id),
       '-infinity'::timestamptz),created_at,id LIMIT 1;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=candidate.workspace_id FOR UPDATE;
 SELECT * INTO j FROM app.study_jobs WHERE id=candidate.id FOR UPDATE;
 IF j.status='publishing' THEN RETURN jsonb_build_object('id',j.id,'publish_only',true); END IF;
 IF j.status<>'queued' THEN RETURN NULL; END IF;
 IF NOT app.study_preview_valid(j.preview_id,true) OR NOT EXISTS(
   SELECT 1 FROM app.study_previews WHERE id=j.preview_id AND expires_at>now()) OR NOT EXISTS(
   SELECT 1 FROM app.model_configs WHERE id=j.model_config_id AND row_version=j.model_config_version
     AND enabled AND deleted_at IS NULL AND purpose='chat') THEN
   UPDATE app.study_jobs SET status='context_invalid',error_code='CONTEXT_CHANGED',completed_at=now() WHERE id=j.id;
   RETURN jsonb_build_object('id',j.id,'skipped',true);
 END IF;
 UPDATE app.study_jobs SET status='running',lease_token=gen_random_uuid(),lease_until=now()+interval '3 minutes'
   WHERE id=j.id RETURNING * INTO j;
 RETURN jsonb_build_object('id',j.id,'lease_token',j.lease_token);
 END $$""",
    "mark_study_started(uuid,uuid)": """CREATE FUNCTION app.mark_study_started(p_id uuid,p_lease uuid) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE j app.study_jobs; p app.study_previews; t app.study_threads; cfg app.model_configs; evidence jsonb; title text;
 BEGIN
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=j.workspace_id FOR UPDATE;
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id FOR UPDATE;
 IF j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease OR j.lease_until<=now() OR j.request_started_at IS NOT NULL THEN RETURN NULL; END IF;
 SELECT * INTO p FROM app.study_previews WHERE id=j.preview_id;
 IF p.expires_at<=now() OR NOT app.study_preview_valid(p.id,true) THEN
   UPDATE app.study_jobs SET status='context_invalid',error_code='CONTEXT_CHANGED',completed_at=now() WHERE id=j.id; RETURN NULL;
 END IF;
 SELECT * INTO cfg FROM app.model_configs WHERE id=j.model_config_id AND row_version=j.model_config_version
   AND enabled AND deleted_at IS NULL AND purpose='chat';
 IF cfg.id IS NULL THEN
   UPDATE app.study_jobs SET status='context_invalid',error_code='MODEL_CONFIG_CHANGED',completed_at=now() WHERE id=j.id; RETURN NULL;
 END IF;
 SELECT * INTO t FROM app.study_threads WHERE id=j.thread_id;
 SELECT v.title INTO title FROM app.question_versions v WHERE v.id=t.question_version_id;
 SELECT COALESCE(jsonb_agg(jsonb_build_object('label',label,'body',body,'title',e.title,
   'version_no',version_no,'metadata',metadata) ORDER BY label),'[]') INTO evidence
   FROM app.study_evidence e WHERE preview_id=p.id;
 IF length(title)+length(t.context_text)+length(p.question)+length(p.history::text)+length(evidence::text)>26000 THEN
   UPDATE app.study_jobs SET status='context_invalid',error_code='CONTEXT_LIMIT',completed_at=now() WHERE id=j.id; RETURN NULL;
 END IF;
 UPDATE app.study_jobs SET request_started_at=now() WHERE id=j.id;
 RETURN jsonb_build_object('id',j.id,'lease_token',j.lease_token,'provider',cfg.provider,'model',cfg.model,
   'base_url',cfg.base_url,'key_ciphertext',cfg.key_ciphertext,'json_mode',cfg.json_mode,
   'mode',p.mode,'context',jsonb_build_object('title',title,'selection',t.selected_text,
   'surrounding_context',t.context_text,'history',p.history,'question',p.question,'intent',p.intent,'mode',p.mode,'evidence',evidence));
 END $$""",
    "finish_study(uuid,uuid,jsonb,jsonb,text)": """CREATE FUNCTION app.finish_study(
 p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE j app.study_jobs;
 BEGIN
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=j.workspace_id FOR UPDATE;
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id FOR UPDATE;
 IF j.status<>'running' OR j.lease_token IS DISTINCT FROM p_lease OR j.lease_until<=now()
   OR j.request_started_at IS NULL THEN RETURN false; END IF;
 IF NOT app.study_preview_valid(j.preview_id,true) OR NOT EXISTS(SELECT 1 FROM app.model_configs
   WHERE id=j.model_config_id AND row_version=j.model_config_version AND enabled AND deleted_at IS NULL) THEN
   UPDATE app.study_jobs SET status='context_invalid',result=NULL,usage=COALESCE(p_usage,'{}'),
     error_code='CONTEXT_CHANGED',completed_at=now(),lease_token=NULL,lease_until=NULL WHERE id=j.id; RETURN false;
 END IF;
 IF p_result IS NOT NULL AND NOT app.study_result_valid(p_result,
   (SELECT mode FROM app.study_previews WHERE id=j.preview_id),j.preview_id) THEN
   p_error:='STUDY_INVALID'; p_result:=NULL;
 END IF;
 IF p_error IS NOT NULL OR p_result IS NULL THEN
   UPDATE app.study_jobs SET status=CASE WHEN p_error='MODEL_OUTCOME_UNKNOWN' THEN 'outcome_unknown' ELSE 'failed' END,
     usage=COALESCE(p_usage,'{}'),error_code=left(COALESCE(p_error,'STUDY_INVALID'),80),
     completed_at=now(),lease_token=NULL,lease_until=NULL WHERE id=j.id;
 ELSE
   UPDATE app.study_jobs SET status='publishing',result=p_result,usage=COALESCE(p_usage,'{}'),
     lease_token=NULL,lease_until=NULL WHERE id=j.id;
 END IF;
 RETURN true; END $$""",
    "publish_study(uuid)": """CREATE FUNCTION app.publish_study(p_id uuid) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE j app.study_jobs; t app.study_threads; p app.study_previews; response jsonb; section jsonb;
   message_id uuid; citation_label text; idx integer:=0;
 BEGIN
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=j.workspace_id FOR UPDATE;
 SELECT * INTO t FROM app.study_threads WHERE id=j.thread_id FOR UPDATE;
 SELECT * INTO j FROM app.study_jobs WHERE id=p_id FOR UPDATE;
 IF j.status='succeeded' THEN RETURN true; END IF;
 IF j.status<>'publishing' THEN RETURN false; END IF;
 IF NOT app.study_preview_valid(j.preview_id,true) OR NOT EXISTS(SELECT 1 FROM app.model_configs
   WHERE id=j.model_config_id AND row_version=j.model_config_version AND enabled AND deleted_at IS NULL) THEN
   UPDATE app.study_jobs SET status='context_invalid',result=NULL,error_code='CONTEXT_CHANGED',completed_at=now() WHERE id=j.id; RETURN false;
 END IF;
 SELECT * INTO p FROM app.study_previews WHERE id=j.preview_id; response:=j.result;
 IF NOT app.study_result_valid(response,p.mode,p.id) THEN
   UPDATE app.study_jobs SET status='failed',result=NULL,error_code='STUDY_INVALID',completed_at=now() WHERE id=j.id;
   RETURN false;
 END IF;
 IF response->>'status'='insufficient' THEN
   UPDATE app.study_jobs SET status='insufficient_evidence',result=NULL,error_code='INSUFFICIENT_EVIDENCE',completed_at=now() WHERE id=j.id;
   RETURN true;
 END IF;
 INSERT INTO app.study_messages(workspace_id,owner_user_id,question_id,thread_id,sequence_no,role,result,job_id,parent_message_id)
 VALUES(j.workspace_id,j.owner_user_id,t.question_id,t.id,t.last_sequence+1,'assistant',response,j.id,j.user_message_id)
 RETURNING id INTO message_id;
 FOR section IN SELECT value FROM jsonb_array_elements(response->'sections') LOOP
   IF jsonb_typeof(section->'evidence') IS DISTINCT FROM 'array' OR length(btrim(section->>'body')) NOT BETWEEN 1 AND 6000
     OR section->>'kind' NOT IN ('explanation','example','comparison','interview_expression','code','limitations')
     THEN RAISE EXCEPTION 'STUDY_INVALID'; END IF;
   IF p.mode='general' AND jsonb_array_length(section->'evidence')<>0 THEN RAISE EXCEPTION 'STUDY_INVALID'; END IF;
   IF p.mode='grounded' AND section->>'kind'<>'limitations' AND jsonb_array_length(section->'evidence')=0 THEN RAISE EXCEPTION 'STUDY_INVALID'; END IF;
   FOR citation_label IN SELECT jsonb_array_elements_text(section->'evidence') LOOP
     IF NOT EXISTS(SELECT 1 FROM app.study_evidence WHERE preview_id=p.id AND study_evidence.label=citation_label) THEN RAISE EXCEPTION 'STUDY_INVALID'; END IF;
     INSERT INTO app.study_message_citations(workspace_id,owner_user_id,thread_id,message_id,preview_id,section_index,label)
     VALUES(j.workspace_id,j.owner_user_id,t.id,message_id,p.id,idx,citation_label);
   END LOOP;
   idx:=idx+1;
 END LOOP;
 UPDATE app.study_threads SET last_sequence=last_sequence+1 WHERE id=t.id;
 UPDATE app.study_jobs SET status='succeeded',result=NULL,assistant_message_id=message_id,completed_at=now() WHERE id=j.id;
 RETURN true; END $$""",
}

RESULT_VALID = """CREATE FUNCTION app.study_result_valid(response jsonb,p_mode text,p_preview uuid)
 RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE section jsonb; response_label jsonb; suggestion jsonb; total integer;
 BEGIN
 IF jsonb_typeof(response) IS DISTINCT FROM 'object' OR octet_length(response::text)>40000
   OR response->>'mode' IS DISTINCT FROM p_mode
   OR COALESCE(response->>'status','') NOT IN ('answered','partial','insufficient')
   OR jsonb_typeof(response->'sections') IS DISTINCT FROM 'array'
   OR jsonb_typeof(response->'limitations') IS DISTINCT FROM 'string'
   OR jsonb_typeof(response->'suggested_questions') IS DISTINCT FROM 'array' THEN RETURN false; END IF;
 IF jsonb_array_length(response->'sections')>6 OR length(response->>'limitations')>1200
   OR jsonb_array_length(response->'suggested_questions')>3 THEN RETURN false; END IF;
 IF response->>'status'='insufficient' THEN
   IF jsonb_array_length(response->'sections')<>0 OR length(btrim(response->>'limitations'))=0 THEN RETURN false; END IF;
 ELSIF jsonb_array_length(response->'sections')=0 THEN RETURN false; END IF;
 total:=length(response->>'limitations');
 FOR section IN SELECT value FROM jsonb_array_elements(response->'sections') LOOP
   IF jsonb_typeof(section) IS DISTINCT FROM 'object'
     OR jsonb_typeof(section->'body') IS DISTINCT FROM 'string'
     OR jsonb_typeof(section->'title') IS DISTINCT FROM 'string'
     OR COALESCE(section->>'kind','') NOT IN ('explanation','example','comparison','interview_expression','code','limitations')
     OR jsonb_typeof(section->'evidence') IS DISTINCT FROM 'array' THEN RETURN false; END IF;
   IF length(btrim(section->>'body')) NOT BETWEEN 1 AND 6000
     OR length(btrim(section->>'title')) NOT BETWEEN 1 AND 100
     OR jsonb_array_length(section->'evidence')>6 THEN RETURN false; END IF;
   total:=total+length(section->>'body');
   IF total>6000 OR (p_mode='general' AND jsonb_array_length(section->'evidence')<>0)
     OR (p_mode='grounded' AND section->>'kind'<>'limitations' AND jsonb_array_length(section->'evidence')=0)
     OR (SELECT count(*)<>count(DISTINCT value) FROM jsonb_array_elements(section->'evidence')) THEN RETURN false; END IF;
   FOR response_label IN SELECT value FROM jsonb_array_elements(section->'evidence') LOOP
     IF jsonb_typeof(response_label)<>'string' OR NOT EXISTS(SELECT 1 FROM app.study_evidence
       WHERE preview_id=p_preview AND study_evidence.label=(response_label#>>'{}')) THEN RETURN false; END IF;
   END LOOP;
 END LOOP;
 FOR suggestion IN SELECT value FROM jsonb_array_elements(response->'suggested_questions') LOOP
   IF jsonb_typeof(suggestion)<>'string' OR length(btrim(suggestion#>>'{}')) NOT BETWEEN 1 AND 200 THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
 END $$"""

SWEEP = """CREATE FUNCTION app.study_sweep() RETURNS boolean LANGUAGE plpgsql
 SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE w uuid; j app.study_jobs;
 BEGIN
 SELECT workspace_id INTO w FROM app.study_threads t WHERE
   (t.status='active' AND NOT app.study_thread_valid(t.id,false)) OR EXISTS(
   SELECT 1 FROM app.study_jobs j WHERE j.thread_id=t.id AND j.status='running' AND j.lease_until<=now())
   ORDER BY t.created_at,t.id LIMIT 1;
 IF w IS NULL THEN RETURN false; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
 PERFORM app.study_invalidate_workspace(w);
 FOR j IN SELECT * FROM app.study_jobs WHERE workspace_id=w AND status='running' AND lease_until<=now() FOR UPDATE LOOP
   UPDATE app.study_jobs SET status=CASE WHEN j.request_started_at IS NULL THEN 'queued' ELSE 'outcome_unknown' END,
     error_code=CASE WHEN j.request_started_at IS NOT NULL THEN 'MODEL_OUTCOME_UNKNOWN' END,
     completed_at=CASE WHEN j.request_started_at IS NOT NULL THEN now() END,
     lease_token=NULL,lease_until=NULL WHERE id=j.id;
 END LOOP;
 RETURN true; END $$"""


def install_lifecycle():
    fn("study_clear(uuid)", """CREATE FUNCTION app.study_clear(p_thread uuid) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 BEGIN
 UPDATE app.study_jobs SET result=NULL,status=CASE WHEN status IN ('queued','running','publishing') THEN 'context_invalid' ELSE status END,
   lease_token=NULL,lease_until=NULL WHERE thread_id=p_thread;
 UPDATE app.study_messages SET body='',result=NULL WHERE thread_id=p_thread AND (body<>'' OR result IS NOT NULL);
 UPDATE app.study_previews SET question='[removed]',history='[]',query='' WHERE thread_id=p_thread;
 UPDATE app.study_evidence SET body='',title='',metadata='{}' WHERE thread_id=p_thread AND (body<>'' OR title<>'');
 UPDATE app.learning_notes n SET body_markdown='',selected_text=NULL,selection_start=NULL,selection_end=NULL
   WHERE source_mode='linked' AND source_study_message_id IN (SELECT id FROM app.study_messages WHERE thread_id=p_thread)
     AND body_markdown<>'';
 END $$""")
    fn("study_invalidate_workspace(uuid)", """CREATE FUNCTION app.study_invalidate_workspace(p_w uuid) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE t app.study_threads;
 BEGIN
 FOR t IN SELECT * FROM app.study_threads WHERE workspace_id=p_w AND status='active' ORDER BY id LOOP
   IF NOT app.study_thread_valid(t.id,false) THEN
     UPDATE app.study_threads SET status='blocked',selected_text='',context_text='' WHERE id=t.id;
     PERFORM app.study_clear(t.id);
   END IF;
 END LOOP;
 END $$""")
    fn("study_source_changed()", """CREATE FUNCTION app.study_source_changed() RETURNS trigger LANGUAGE plpgsql
 SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 BEGIN
 IF TG_TABLE_NAME='learning_notes' THEN
   IF NEW.source_study_message_id IS NOT NULL AND NEW.source_mode='linked' AND
     (TG_OP='INSERT' OR NEW.body_markdown IS DISTINCT FROM OLD.body_markdown) THEN
     IF NOT EXISTS(SELECT 1 FROM app.study_messages m WHERE m.id=NEW.source_study_message_id
       AND m.workspace_id=NEW.workspace_id AND m.owner_user_id=NEW.owner_user_id
       AND m.question_id=NEW.question_id AND m.role='assistant' AND m.result IS NOT NULL
       AND app.study_thread_valid(m.thread_id,false)) AND NEW.body_markdown<>'' THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
   END IF;
 ELSE
   PERFORM app.study_invalidate_workspace(NEW.workspace_id);
 END IF;
 RETURN NEW; END $$""")
    for table, columns in (
        ("documents", "deleted_at,current_version_id,license_state,publication_state"),
        ("document_versions", "content_status"), ("questions", "status,deleted_at"),
        ("answer_versions", "review_state"), ("extraction_jobs", "status"),
        ("question_occurrences", "invalidated_at,review_state"), ("occurrence_question_links", "status,valid_to"),
    ):
        change = " OR ".join(f"OLD.{col} IS DISTINCT FROM NEW.{col}" for col in columns.split(","))
        op.execute(f"""CREATE TRIGGER study_source_change AFTER UPDATE OF {columns} ON app.{table}
          FOR EACH ROW WHEN ({change}) EXECUTE FUNCTION app.study_source_changed()""")
    op.execute("""CREATE TRIGGER study_note_guard BEFORE INSERT OR UPDATE ON app.learning_notes
      FOR EACH ROW EXECUTE FUNCTION app.study_source_changed()""")
    # Patch deployed functions through this forward migration, not their source files.
    connection = op.get_bind()
    write = connection.exec_driver_sql("SELECT pg_get_functiondef('app.learning_write(text,uuid,jsonb,uuid,text)'::regprocedure)").scalar_one()
    write = write.replace("IF p_op='note_update' THEN", """IF p_op='note_update' THEN
     IF n.source_mode='linked' AND NOT app.study_note_visible(n.id) THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;""")
    op.execute(write)
    merge = connection.exec_driver_sql("SELECT pg_get_functiondef('app.learning_merge(uuid,uuid,bigint,boolean)'::regprocedure)").scalar_one()
    merge = merge.replace("AND answer_version_id IS NULL;", "AND answer_version_id IS NULL AND source_study_message_id IS NULL;")
    op.execute(merge)
    preview = connection.exec_driver_sql("SELECT pg_get_functiondef('app.learning_merge_preview(uuid,uuid)'::regprocedure)").scalar_one()
    preview = preview.replace("AND answer_version_id IS NOT NULL)", "AND (answer_version_id IS NOT NULL OR source_mode='linked'))")
    preview = preview.replace("OR EXISTS(SELECT 1 FROM app.study_events", """OR EXISTS(SELECT 1 FROM app.study_threads WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source) AND status<>'deleted')
     OR EXISTS(SELECT 1 FROM app.study_events""")
    op.execute(preview)
    unavailable = connection.exec_driver_sql("SELECT pg_get_functiondef('app.learning_unavailable()'::regprocedure)").scalar_one()
    unavailable = unavailable.replace("(answer_version_id IS NOT NULL AND NOT app.answer_visible(answer_version_id)))",
      "(answer_version_id IS NOT NULL AND NOT app.answer_visible(answer_version_id)) OR NOT app.study_note_visible(id))")
    op.execute(unavailable)


MANAGE = """CREATE FUNCTION app.study_manage(p_id uuid) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE t app.study_threads; visible boolean; current_context boolean; value jsonb;
 BEGIN
 SELECT * INTO t FROM app.study_threads WHERE id=p_id AND workspace_id=app.request_workspace_id()
   AND owner_user_id=app.request_user_id();
 IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
 visible:=app.study_thread_valid(t.id,false); current_context:=app.study_thread_valid(t.id,true);
 value:=jsonb_build_object('id',t.id,'question_id',t.question_id,'row_version',t.row_version,
   'created_at',t.created_at,'available',visible,'can_continue',current_context,
   'status',CASE WHEN NOT visible AND t.status='active' THEN 'blocked'
                WHEN visible AND NOT current_context THEN 'archived' ELSE t.status END,
   'last_sequence',t.last_sequence);
 IF visible THEN value:=value||jsonb_build_object('question_version_id',t.question_version_id,
   'anchor_kind',t.anchor_kind,'answer_version_id',t.answer_version_id,'answer_section_id',t.answer_section_id,
   'start_cp',t.start_cp,'end_cp',t.end_cp,'selected_text',t.selected_text,'context_text',t.context_text,
   'source_hash',t.source_hash,
   'suggested_reference_ids',COALESCE((SELECT jsonb_agg(s.document_id) FROM app.answer_job_sources s
     JOIN app.answer_versions a ON a.generation_job_id=s.job_id WHERE a.id=t.answer_version_id),'[]'));
 END IF;
 RETURN value; END $$"""

JOB_META = """CREATE FUNCTION app.study_job_meta(p_id uuid) RETURNS jsonb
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
 END $$"""

UNAVAILABLE = """CREATE FUNCTION app.study_unavailable() RETURNS jsonb LANGUAGE sql STABLE
 SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT COALESCE(jsonb_agg(value),'[]') FROM (SELECT jsonb_build_object('id',t.id,'question_id',t.question_id,
   'row_version',t.row_version,'status','blocked') value FROM app.study_threads t
   WHERE t.workspace_id=app.request_workspace_id() AND t.owner_user_id=app.request_user_id()
     AND t.status<>'deleted' AND NOT app.study_thread_valid(t.id,false)
   ORDER BY t.created_at DESC,t.id LIMIT 200) rows $$"""

IMPACT = """CREATE FUNCTION app.study_impact(p_id uuid) RETURNS jsonb LANGUAGE plpgsql
 SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE t app.study_threads; count_notes integer; fingerprint text;
 BEGIN
 SELECT * INTO t FROM app.study_threads WHERE id=p_id AND workspace_id=app.request_workspace_id()
   AND owner_user_id=app.request_user_id();
 IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
 SELECT count(*),COALESCE(string_agg(n.id::text||':'||n.row_version::text,',' ORDER BY n.id),'')
 INTO count_notes,fingerprint FROM app.learning_notes n JOIN app.study_messages m ON m.id=n.source_study_message_id
 WHERE m.thread_id=t.id AND n.source_mode='linked' AND n.deleted_at IS NULL;
 RETURN jsonb_build_object('row_version',t.row_version,'linked_notes',count_notes,
   'impact_revision',encode(sha256(convert_to(t.id::text||':'||t.row_version::text||':'||fingerprint,'UTF8')),'hex'));
 END $$"""

WRITE = """CREATE FUNCTION app.study_write(p_op text,p_id uuid,p jsonb,p_key uuid,p_hash text)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id(); t app.study_threads;
   old app.study_commands; receipt app.study_commands; preview app.study_previews; j app.study_jobs;
   cfg app.model_configs; q app.questions; n app.learning_notes; msg app.study_messages;
   whole_text text; chosen text; surroundings text; av uuid; sec uuid; revision bigint;
   new_id uuid; note_id uuid; job_id uuid; message_id uuid; preview_id uuid;
   history jsonb; sources jsonb; item jsonb; total_chars integer; impact jsonb; retry_job app.study_jobs;
 BEGIN
 IF u IS NULL THEN RAISE EXCEPTION 'AUTH_REQUIRED'; END IF;
 IF p_key IS NULL OR p_hash IS NULL OR p_hash !~ '^[0-9a-f]{64}$' OR p_id IS NULL OR
   p_op IS NULL OR p_op NOT IN ('thread','preview','send','retry','cancel','note','delete','independent')
   THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
 SELECT * INTO old FROM app.study_commands WHERE workspace_id=w AND owner_user_id=u AND request_key=p_key;
 IF FOUND THEN
   IF old.operation<>p_op OR old.resource_id<>p_id OR old.payload_hash<>p_hash THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT'; END IF;
   RETURN to_jsonb(old)-'payload_hash'-'owner_user_id'-'workspace_id';
 END IF;
 IF p_op='thread' THEN
   IF NOT app.learning_question_visible(p_id) THEN RAISE EXCEPTION 'QUESTION_UNAVAILABLE'; END IF;
   SELECT * INTO q FROM app.questions WHERE id=p_id AND workspace_id=w AND owner_user_id=u;
   IF q.current_version_id IS DISTINCT FROM (p->>'question_version_id')::uuid THEN RAISE EXCEPTION 'CONTEXT_CHANGED'; END IF;
   IF p->>'anchor_kind' IS NULL OR p->>'anchor_kind' NOT IN
     ('question_title','answer_section','question_whole','answer_section_whole') THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   av:=(p->>'answer_version_id')::uuid; sec:=(p->>'answer_section_id')::uuid;
   IF p->>'anchor_kind' LIKE 'answer%' THEN
     IF av IS NULL OR sec IS NULL OR NOT app.answer_visible(av) THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
     SELECT s.body,a_set.row_version INTO whole_text,revision FROM app.answer_sections s
       JOIN app.answer_versions a ON a.id=s.answer_version_id JOIN app.answer_sets a_set ON a_set.id=a.answer_set_id
       WHERE s.id=sec AND a.id=av AND a.question_id=q.id AND a.question_version_id=q.current_version_id
         AND a.workspace_id=w;
   ELSE
     IF av IS NOT NULL OR sec IS NOT NULL THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
     SELECT title INTO whole_text FROM app.question_versions WHERE id=q.current_version_id;
   END IF;
   IF whole_text IS NULL THEN RAISE EXCEPTION 'SELECTION_INVALID'; END IF;
   IF p->>'anchor_kind' LIKE '%whole' THEN
     IF p->>'start_cp' IS NOT NULL OR p->>'end_cp' IS NOT NULL OR p->>'selected_text' IS NOT NULL
       THEN RAISE EXCEPTION 'SELECTION_INVALID'; END IF;
     IF length(whole_text)>6000 THEN RAISE EXCEPTION 'CONTEXT_LIMIT'; END IF;
     chosen:=whole_text; surroundings:=whole_text;
   ELSE
     IF p->>'start_cp' IS NULL OR p->>'end_cp' IS NULL OR p->>'selected_text' IS NULL OR
       (p->>'start_cp')::integer<0 OR (p->>'end_cp')::integer>(length(whole_text)) OR
       (p->>'end_cp')::integer-(p->>'start_cp')::integer NOT BETWEEN 1 AND 600
       THEN RAISE EXCEPTION 'SELECTION_INVALID'; END IF;
     chosen:=substring(whole_text FROM (p->>'start_cp')::integer+1 FOR
       (p->>'end_cp')::integer-(p->>'start_cp')::integer);
     IF chosen IS DISTINCT FROM p->>'selected_text' OR length(btrim(chosen))=0 THEN RAISE EXCEPTION 'SELECTION_INVALID'; END IF;
     surroundings:=substring(whole_text FROM GREATEST(1,(p->>'start_cp')::integer-700) FOR 2000);
   END IF;
   IF (SELECT count(*) FROM app.study_threads WHERE workspace_id=w AND owner_user_id=u AND status<>'deleted')>=200
     OR (SELECT count(*) FROM app.study_threads WHERE workspace_id=w AND owner_user_id=u AND question_id=q.id AND status<>'deleted')>=20
     THEN RAISE EXCEPTION 'THREAD_LIMIT'; END IF;
   INSERT INTO app.study_threads(workspace_id,owner_user_id,question_id,question_version_id,anchor_kind,
     answer_version_id,answer_section_id,answer_revision,start_cp,end_cp,selected_text,context_text,source_hash)
   VALUES(w,u,q.id,q.current_version_id,p->>'anchor_kind',av,sec,revision,(p->>'start_cp')::integer,
     (p->>'end_cp')::integer,chosen,surroundings,encode(sha256(convert_to(whole_text,'UTF8')),'hex')) RETURNING * INTO t;
 ELSIF p_op IN ('cancel','retry') THEN
   SELECT * INTO j FROM app.study_jobs WHERE id=p_id AND workspace_id=w AND owner_user_id=u;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
   SELECT * INTO t FROM app.study_threads WHERE id=j.thread_id FOR UPDATE;
 ELSIF p_op='note' THEN
   SELECT * INTO msg FROM app.study_messages WHERE id=p_id AND workspace_id=w AND owner_user_id=u;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
   SELECT * INTO t FROM app.study_threads WHERE id=msg.thread_id FOR UPDATE;
 ELSIF p_op='independent' THEN
   SELECT * INTO n FROM app.learning_notes WHERE id=p_id AND workspace_id=w AND owner_user_id=u AND deleted_at IS NULL FOR UPDATE;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
   SELECT * INTO msg FROM app.study_messages WHERE id=n.source_study_message_id;
   SELECT * INTO t FROM app.study_threads WHERE id=msg.thread_id FOR UPDATE;
 ELSE
   SELECT * INTO t FROM app.study_threads WHERE id=p_id AND workspace_id=w AND owner_user_id=u FOR UPDATE;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
 END IF;
 IF p_op='preview' THEN
   IF NOT app.study_thread_valid(t.id,true) THEN RAISE EXCEPTION 'CONTEXT_CHANGED'; END IF;
   IF t.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p->>'mode' IS NULL OR p->>'mode' NOT IN ('grounded','general') OR
     p->>'question' IS NULL OR length(btrim(p->>'question')) NOT BETWEEN 1 AND 1200 OR
     p->>'intent' IS NULL OR p->>'intent' NOT IN ('explain','example','compare','custom')
     THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   IF EXISTS(SELECT 1 FROM app.study_jobs WHERE thread_id=t.id AND status IN ('queued','running','publishing')) THEN RAISE EXCEPTION 'THREAD_BUSY'; END IF;
   SELECT * INTO cfg FROM app.model_configs WHERE id=(p->>'model_config_id')::uuid
     AND workspace_id=w AND owner_user_id=u AND enabled AND deleted_at IS NULL AND purpose='chat';
   IF cfg.id IS NULL OR cfg.row_version IS DISTINCT FROM (p->>'model_config_version')::bigint THEN RAISE EXCEPTION 'MODEL_CONFIG_CHANGED'; END IF;
   IF (SELECT count(*) FROM app.study_previews WHERE workspace_id=w AND owner_user_id=u AND created_at>now()-interval '24 hours')>=100
     THEN RAISE EXCEPTION 'BUDGET_EXCEEDED'; END IF;
   IF (SELECT count(*) FROM app.study_previews WHERE workspace_id=w AND owner_user_id=u AND expires_at>now()
     AND consumed_job_id IS NULL)>=5 THEN RAISE EXCEPTION 'PREVIEW_LIMIT'; END IF;
   SELECT * INTO msg FROM app.study_messages WHERE thread_id=t.id ORDER BY sequence_no DESC LIMIT 1;
   IF p->>'retry_job_id' IS NOT NULL THEN
     SELECT * INTO retry_job FROM app.study_jobs WHERE id=(p->>'retry_job_id')::uuid AND thread_id=t.id
       AND status IN ('failed','outcome_unknown','insufficient_evidence');
     IF retry_job.id IS NULL OR msg.role IS DISTINCT FROM 'user' OR msg.id IS DISTINCT FROM retry_job.user_message_id OR
       msg.body IS DISTINCT FROM p->>'question' OR
       EXISTS(SELECT 1 FROM app.study_jobs WHERE thread_id=t.id AND created_at>retry_job.created_at)
       OR (SELECT count(*) FROM app.study_jobs WHERE user_message_id=msg.id)>=3
       THEN RAISE EXCEPTION 'RETRY_UNAVAILABLE'; END IF;
   ELSE
     IF msg.role='user' THEN RAISE EXCEPTION 'RETRY_REQUIRED'; END IF;
     IF t.last_sequence>=12 THEN RAISE EXCEPTION 'THREAD_LIMIT'; END IF;
   END IF;
   sources:=COALESCE(p->'sources','[]');
   IF jsonb_typeof(sources)<>'array' OR jsonb_array_length(sources)>10 OR
     NOT app.study_sources_valid(sources,w,u,true) OR (p->>'mode'='general' AND jsonb_array_length(sources)>0)
     THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
   SELECT COALESCE(jsonb_agg(jsonb_build_object('role',role,'content',
     CASE WHEN role='user' THEN body ELSE result::text END) ORDER BY sequence_no),'[]')
     INTO history FROM app.study_messages WHERE thread_id=t.id
       AND (retry_job.id IS NULL OR id<>retry_job.user_message_id);
   IF length(history::text)>12000 OR length(t.context_text)+(SELECT length(title) FROM app.question_versions WHERE id=t.question_version_id)>6000
     THEN RAISE EXCEPTION 'CONTEXT_LIMIT'; END IF;
   INSERT INTO app.study_previews(workspace_id,owner_user_id,thread_id,thread_version,question,intent,mode,
     model_config_id,model_config_version,query,sources,history,context_hash,preview_hash,retry_job_id,parent_message_id)
   VALUES(w,u,t.id,t.row_version,p->>'question',p->>'intent',p->>'mode',cfg.id,cfg.row_version,
     left(COALESCE(p->>'query',''),4000),sources,history,encode(sha256(convert_to(history::text||t.source_hash,'UTF8')),'hex'),
     repeat('0',64),retry_job.id,CASE WHEN msg.role='assistant' THEN msg.id END) RETURNING * INTO preview;
   IF jsonb_typeof(COALESCE(p->'evidence','[]'))<>'array' OR jsonb_array_length(COALESCE(p->'evidence','[]'))>6
     OR (p->>'mode'='general' AND jsonb_array_length(COALESCE(p->'evidence','[]'))>0) THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   total_chars:=0;
   FOR item IN SELECT value FROM jsonb_array_elements(COALESCE(p->'evidence','[]')) LOOP
     INSERT INTO app.study_evidence(workspace_id,owner_user_id,thread_id,preview_id,label,
       document_id,document_version_id,chunk_id,body,content_hash,source_char_start,source_char_end,title,version_no,metadata)
     SELECT w,u,t.id,preview.id,'E'||((SELECT count(*) FROM app.study_evidence WHERE preview_id=preview.id)+1)::text,
       v.document_id,v.id,r.id,r.body,r.content_hash,r.source_char_start,r.source_char_end,v.title_snapshot,v.version_no,v.reference_metadata
     FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
       JOIN app.document_versions v ON v.id=s.document_version_id
     WHERE r.id=(item->>'chunk_id')::uuid AND r.workspace_id=w AND r.invalidated_at IS NULL
       AND EXISTS(SELECT 1 FROM jsonb_array_elements(sources) src WHERE (src->>'document_version_id')::uuid=v.id)
       AND s.extraction_job_id IS NULL;
     IF NOT FOUND THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
   END LOOP;
   SELECT COALESCE(sum(length(body)),0) INTO total_chars FROM app.study_evidence WHERE preview_id=preview.id;
   IF total_chars>8000 THEN RAISE EXCEPTION 'CONTEXT_LIMIT'; END IF;
   UPDATE app.study_previews SET preview_hash=encode(sha256(convert_to(
     (to_jsonb(preview)-'preview_hash'-'updated_at'-'row_version')::text||
     COALESCE((SELECT jsonb_agg(jsonb_build_object('chunk_id',chunk_id,'hash',content_hash) ORDER BY label)::text
       FROM app.study_evidence WHERE preview_id=preview.id),''),'UTF8')),'hex') WHERE id=preview.id;
   preview_id:=preview.id;
 ELSIF p_op IN ('send','retry') THEN
   IF p_op='retry' AND j.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p_op='send' AND t.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p->>'consent' IS DISTINCT FROM 'true' THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   SELECT * INTO preview FROM app.study_previews WHERE id=(p->>'preview_id')::uuid AND thread_id=t.id FOR UPDATE;
   IF preview.id IS NULL OR preview.preview_hash IS DISTINCT FROM p->>'preview_hash' OR preview.thread_version<>t.row_version
     OR preview.consumed_job_id IS NOT NULL THEN RAISE EXCEPTION 'CONTEXT_CHANGED'; END IF;
   IF preview.expires_at<=now() THEN RAISE EXCEPTION 'PREVIEW_EXPIRED'; END IF;
   IF NOT app.study_preview_valid(preview.id,true) THEN RAISE EXCEPTION 'CONTEXT_CHANGED'; END IF;
   IF (p_op='retry') IS DISTINCT FROM (preview.retry_job_id IS NOT NULL) OR
     (p_op='retry' AND preview.retry_job_id IS DISTINCT FROM j.id) THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   IF EXISTS(SELECT 1 FROM app.study_jobs WHERE thread_id=t.id AND status IN ('queued','running','publishing')) THEN RAISE EXCEPTION 'THREAD_BUSY'; END IF;
   IF (SELECT count(*) FROM app.study_jobs WHERE workspace_id=w AND owner_user_id=u AND status IN ('queued','running','publishing'))>=2 OR
     (SELECT count(*) FROM app.study_jobs WHERE workspace_id=w AND owner_user_id=u AND created_at>now()-interval '24 hours')>=60
     THEN RAISE EXCEPTION 'BUDGET_EXCEEDED'; END IF;
   SELECT * INTO cfg FROM app.model_configs WHERE id=preview.model_config_id AND workspace_id=w AND owner_user_id=u
     AND enabled AND deleted_at IS NULL AND purpose='chat';
   IF cfg.id IS NULL OR cfg.row_version<>preview.model_config_version THEN RAISE EXCEPTION 'MODEL_CONFIG_CHANGED'; END IF;
   IF p_op='retry' THEN
     SELECT * INTO msg FROM app.study_messages WHERE thread_id=t.id ORDER BY sequence_no DESC LIMIT 1;
     IF msg.id IS DISTINCT FROM j.user_message_id OR msg.role IS DISTINCT FROM 'user' OR
       j.status NOT IN ('failed','outcome_unknown','insufficient_evidence') OR
       EXISTS(SELECT 1 FROM app.study_jobs WHERE thread_id=t.id AND created_at>j.created_at)
       OR (SELECT count(*) FROM app.study_jobs WHERE user_message_id=msg.id)>=3 THEN RAISE EXCEPTION 'RETRY_UNAVAILABLE'; END IF;
     message_id:=msg.id;
   ELSE
     IF t.last_sequence>=12 OR t.last_sequence%2=1 THEN RAISE EXCEPTION 'THREAD_LIMIT'; END IF;
     INSERT INTO app.study_messages(workspace_id,owner_user_id,question_id,thread_id,sequence_no,role,body,parent_message_id)
     VALUES(w,u,t.question_id,t.id,t.last_sequence+1,'user',preview.question,preview.parent_message_id) RETURNING id INTO message_id;
     UPDATE app.study_threads SET last_sequence=last_sequence+1 WHERE id=t.id;
   END IF;
   INSERT INTO app.study_jobs(workspace_id,owner_user_id,thread_id,preview_id,user_message_id,
     model_config_id,model_config_version,provider,model,model_name,supersedes_job_id,status,error_code,completed_at)
   VALUES(w,u,t.id,preview.id,message_id,cfg.id,cfg.row_version,cfg.provider,cfg.model,cfg.name,preview.retry_job_id,
     CASE WHEN preview.mode='grounded' AND NOT EXISTS(SELECT 1 FROM app.study_evidence WHERE preview_id=preview.id)
       THEN 'insufficient_evidence' ELSE 'queued' END,
     CASE WHEN preview.mode='grounded' AND NOT EXISTS(SELECT 1 FROM app.study_evidence WHERE preview_id=preview.id)
       THEN 'INSUFFICIENT_EVIDENCE' END,
     CASE WHEN preview.mode='grounded' AND NOT EXISTS(SELECT 1 FROM app.study_evidence WHERE preview_id=preview.id)
       THEN now() END) RETURNING id INTO job_id;
   UPDATE app.study_previews SET consumed_job_id=job_id WHERE id=preview.id;
   preview_id:=preview.id;
   UPDATE app.study_threads SET updated_at=now() WHERE id=t.id;
 ELSIF p_op='cancel' THEN
   IF j.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF j.status IN ('queued','running','publishing') THEN
     UPDATE app.study_jobs SET status='cancelled',result=NULL,lease_token=NULL,lease_until=NULL,completed_at=now() WHERE id=j.id;
   END IF;
   job_id:=j.id;
 ELSIF p_op='note' THEN
   IF NOT app.study_thread_valid(t.id,false) OR msg.role<>'assistant' OR msg.result IS NULL THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
   IF msg.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p->>'body' IS NULL OR length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   SELECT c.note_id INTO note_id FROM app.study_commands c WHERE c.workspace_id=w AND c.owner_user_id=u
     AND c.operation='note' AND c.resource_id=msg.id ORDER BY c.created_at LIMIT 1;
   IF note_id IS NULL THEN
     IF (SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND deleted_at IS NULL)>=2000 OR
       (SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND question_id=t.question_id AND deleted_at IS NULL)>=50
       THEN RAISE EXCEPTION 'NOTE_LIMIT'; END IF;
     INSERT INTO app.learning_notes(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
       body_markdown,source_study_message_id,source_mode)
     VALUES(w,u,w,t.question_id,t.question_version_id,p->>'body',msg.id,'linked') RETURNING id INTO note_id;
     PERFORM app.learning_event(t.question_id,'note_created',t.question_version_id,NULL,NULL,note_id,NULL,NULL,
       jsonb_build_object('origin','study_assistant','mode',msg.result->>'mode'));
   END IF;
 ELSIF p_op='independent' THEN
   IF t.id IS NULL OR n.source_mode<>'linked' OR NOT app.study_thread_valid(t.id,false) THEN RAISE EXCEPTION 'SOURCE_UNAVAILABLE'; END IF;
   IF n.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p->>'body' IS NULL OR length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   UPDATE app.learning_notes SET body_markdown=p->>'body',source_mode='independent',source_study_message_id=NULL,
     answer_version_id=NULL,answer_workspace_id=NULL,answer_section_id=NULL,selection_start=NULL,selection_end=NULL,
     selected_text=NULL,note_kind='question' WHERE id=n.id;
   note_id:=n.id;
   PERFORM app.learning_event(t.question_id,'note_updated',n.question_version_id,NULL,NULL,note_id,NULL,NULL,'{"origin":"independent"}');
 ELSIF p_op='delete' THEN
   impact:=app.study_impact(t.id);
   IF t.row_version IS DISTINCT FROM (p->>'row_version')::bigint OR impact->>'impact_revision' IS DISTINCT FROM p->>'impact_revision'
     THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   UPDATE app.study_threads SET status='deleted',deleted_at=COALESCE(deleted_at,now()),selected_text='',context_text='' WHERE id=t.id;
   PERFORM app.study_clear(t.id);
 END IF;
 INSERT INTO app.study_commands(workspace_id,owner_user_id,operation,request_key,payload_hash,resource_id,
   thread_id,note_id,job_id,preview_id)
 VALUES(w,u,p_op,p_key,p_hash,p_id,t.id,note_id,job_id,preview_id) RETURNING * INTO receipt;
 RETURN to_jsonb(receipt)-'payload_hash'-'owner_user_id'-'workspace_id';
 END $$"""


def downgrade():
    raise RuntimeError("Destructive downgrade disabled; use a reviewed forward migration.")
