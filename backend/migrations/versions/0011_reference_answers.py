"""Durable, single-attempt answer jobs; source-gated immutable answers."""
from alembic import op

revision = "0011_reference_answers"
down_revision = "0010_reference_library"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE app.answer_generation_jobs (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id), question_id uuid NOT NULL, question_version_id uuid NOT NULL,
      model_config_id uuid NOT NULL, config_version bigint NOT NULL, provider text NOT NULL, model text NOT NULL,
      client_request_id uuid NOT NULL, payload_hash text NOT NULL, preview_hash text NOT NULL,
      prompt_version text NOT NULL, retrieval_version text NOT NULL, schema_version integer NOT NULL DEFAULT 1 CHECK(schema_version=1),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','running','succeeded','insufficient_evidence','failed','cancelled','invalidated')),
      consent_at timestamptz NOT NULL DEFAULT now(), error_code text,
      usage jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(usage)='object'),
      lease_token uuid, lease_until timestamptz, attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 1),
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,question_id,question_version_id) REFERENCES app.question_versions(workspace_id,question_id,id),
      FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id)
    )""")
    op.execute("""CREATE UNIQUE INDEX uq_live_answer_job ON app.answer_generation_jobs(workspace_id,question_id)
      WHERE status IN ('queued','running')""")
    op.execute("CREATE INDEX ix_answer_queue ON app.answer_generation_jobs(status,created_at,id)")
    op.execute("""CREATE TABLE app.answer_job_sources (
      workspace_id uuid NOT NULL, job_id uuid NOT NULL, document_id uuid NOT NULL, document_version_id uuid NOT NULL,
      PRIMARY KEY(workspace_id,job_id,document_version_id),
      FOREIGN KEY(workspace_id,job_id) REFERENCES app.answer_generation_jobs(workspace_id,id),
      FOREIGN KEY(workspace_id,document_id,document_version_id) REFERENCES app.document_versions(workspace_id,document_id,id)
    )""")
    op.execute("""CREATE TABLE app.answer_job_evidence (
      workspace_id uuid NOT NULL, job_id uuid NOT NULL, chunk_id uuid NOT NULL, document_version_id uuid NOT NULL,
      label text NOT NULL CHECK(label ~ '^E[1-8]$'), ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 7),
      content_hash text NOT NULL, score real NOT NULL,
      PRIMARY KEY(workspace_id,job_id,chunk_id), UNIQUE(workspace_id,job_id,label), UNIQUE(workspace_id,job_id,ordinal),
      FOREIGN KEY(workspace_id,job_id,document_version_id)
        REFERENCES app.answer_job_sources(workspace_id,job_id,document_version_id),
      FOREIGN KEY(workspace_id,chunk_id,content_hash) REFERENCES app.retrieval_chunks(workspace_id,id,content_hash)
    )""")
    op.execute("""ALTER TABLE app.answer_versions ADD COLUMN generation_job_id uuid,
      ADD COLUMN parent_version_id uuid, ADD COLUMN revision_reason text,
      ADD COLUMN coverage text CHECK(coverage IN ('complete','partial')),
      ADD COLUMN client_request_id uuid, ADD COLUMN request_hash text,
      ADD FOREIGN KEY(workspace_id,generation_job_id) REFERENCES app.answer_generation_jobs(workspace_id,id),
      ADD FOREIGN KEY(workspace_id,answer_set_id,parent_version_id) REFERENCES app.answer_versions(workspace_id,answer_set_id,id)""")
    op.execute("""CREATE UNIQUE INDEX uq_answer_revision_key ON app.answer_versions(workspace_id,created_by,client_request_id)
      WHERE client_request_id IS NOT NULL""")
    op.execute("""CREATE UNIQUE INDEX uq_generated_answer ON app.answer_versions(workspace_id,generation_job_id)
      WHERE parent_version_id IS NULL AND generation_job_id IS NOT NULL""")
    op.execute("""CREATE TRIGGER bump_version BEFORE UPDATE ON app.answer_generation_jobs
      FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")

    executor_select = ("question_versions", "document_segments", "retrieval_chunks")
    executor_write = ("answer_generation_jobs", "answer_job_sources", "answer_job_evidence",
                      "answer_sets", "answer_versions", "answer_sections", "answer_citations")
    for table in executor_write[:3]:
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
    for table in executor_select:
        op.execute(f"GRANT SELECT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY answer_executor ON app.{table} FOR SELECT TO interviewflow_auth_executor USING(true)")
    for table in executor_write:
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY answer_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
    op.execute("GRANT UPDATE(content_revision) ON app.workspaces TO interviewflow_auth_executor")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")

    functions = {
      "answer_dependencies(uuid,boolean)": """CREATE FUNCTION app.answer_dependencies(p_job uuid,p_current boolean)
        RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT EXISTS(SELECT 1 FROM app.answer_generation_jobs j
          JOIN app.app_users u ON u.id=j.owner_user_id AND u.status='active'
          JOIN app.workspaces w ON w.id=j.workspace_id AND w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
          JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.status='active' AND m.role='owner'
          JOIN app.questions q ON q.id=j.question_id AND q.workspace_id=w.id AND q.owner_user_id=u.id
            AND q.status='approved' AND q.deleted_at IS NULL
          WHERE j.id=p_job AND (NOT p_current OR q.current_version_id=j.question_version_id)
          AND EXISTS(SELECT 1 FROM app.occurrence_question_links l
            JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.workspace_id=w.id
              AND o.review_state='approved' AND o.invalidated_at IS NULL
            JOIN app.extraction_jobs x ON x.id=o.extraction_job_id AND x.workspace_id=w.id AND x.owner_user_id=u.id AND x.status='approved'
            JOIN app.documents d ON d.id=x.document_id AND d.workspace_id=w.id AND d.deleted_at IS NULL
              AND d.current_version_id=x.document_version_id AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
            JOIN app.document_versions v ON v.id=x.document_version_id AND v.content_status='available'
            WHERE l.question_id=q.id AND l.question_workspace_id=w.id AND l.workspace_id=w.id
              AND l.status='accepted' AND l.valid_to IS NULL)
          AND EXISTS(SELECT 1 FROM app.answer_job_evidence e WHERE e.job_id=j.id)
          AND NOT EXISTS(SELECT 1 FROM app.answer_job_sources s
            JOIN app.documents d ON d.id=s.document_id JOIN app.document_versions v ON v.id=s.document_version_id
            WHERE s.job_id=j.id AND (d.workspace_id<>w.id OR d.owner_user_id<>u.id
              OR d.document_kind<>'technical_reference' OR d.deleted_at IS NOT NULL
              OR d.license_state='revoked' OR d.publication_state='withdrawn' OR v.content_status<>'available'
              OR (p_current AND d.current_version_id<>v.id)))
          AND NOT EXISTS(SELECT 1 FROM app.answer_job_evidence e JOIN app.retrieval_chunks r ON r.id=e.chunk_id
            JOIN app.document_segments s ON s.id=r.document_segment_id
            WHERE e.job_id=j.id AND (r.invalidated_at IS NOT NULL OR r.content_hash<>e.content_hash
              OR s.document_version_id<>e.document_version_id OR s.extraction_job_id IS NOT NULL))) $$""",
      "answer_job_visible(uuid)": """CREATE FUNCTION app.answer_job_visible(p_job uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT EXISTS(SELECT 1 FROM app.answer_generation_jobs j WHERE j.id=p_job
          AND j.workspace_id=app.request_workspace_id() AND j.owner_user_id=app.request_user_id()
          AND app.answer_dependencies(j.id,false)) $$""",
      "answer_visible(uuid)": """CREATE FUNCTION app.answer_visible(p_version uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT EXISTS(SELECT 1 FROM app.answer_versions v JOIN app.answer_sets a ON a.id=v.answer_set_id
          WHERE v.id=p_version AND a.workspace_id=app.request_workspace_id() AND a.owner_user_id=app.request_user_id()
          AND a.deleted_at IS NULL AND v.review_state<>'withdrawn'
          AND app.answer_job_visible(v.generation_job_id)) $$""",
      "answer_budget()": """CREATE FUNCTION app.answer_budget() RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT jsonb_build_object('daily',count(*) FILTER(WHERE created_at>now()-interval '24 hours'),
          'active',count(*) FILTER(WHERE status IN ('queued','running')))
        FROM app.answer_generation_jobs WHERE workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() $$""",
      "next_answer_version(uuid)": """CREATE FUNCTION app.next_answer_version(p_set uuid) RETURNS integer
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT COALESCE(max(v.version_no),0)+1 FROM app.answer_versions v JOIN app.answer_sets a ON a.id=v.answer_set_id
          WHERE a.id=p_set AND a.workspace_id=app.request_workspace_id() AND a.owner_user_id=app.request_user_id() $$""",
      "answer_already_withdrawn(uuid)": """CREATE FUNCTION app.answer_already_withdrawn(p_id uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT EXISTS(SELECT 1 FROM app.answer_versions v JOIN app.answer_sets a ON a.id=v.answer_set_id
          WHERE v.id=p_id AND a.workspace_id=app.request_workspace_id() AND a.owner_user_id=app.request_user_id()
            AND v.review_state='withdrawn') $$""",
      "answer_revision_replay(uuid)": """CREATE FUNCTION app.answer_revision_replay(p_key uuid) RETURNS jsonb
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        SELECT jsonb_build_object('id',id,'request_hash',request_hash) FROM app.answer_versions
          WHERE client_request_id=p_key AND workspace_id=app.request_workspace_id() AND created_by=app.request_user_id() $$""",
      "claim_answer()": """CREATE FUNCTION app.claim_answer() RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        DECLARE job app.answer_generation_jobs; BEGIN
          UPDATE app.answer_generation_jobs SET status='failed',error_code='MODEL_OUTCOME_UNKNOWN',
            lease_token=NULL,lease_until=NULL WHERE status='running' AND lease_until<clock_timestamp();
          SELECT * INTO job FROM app.answer_generation_jobs WHERE status='queued'
            ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
          IF job.id IS NULL THEN RETURN NULL; END IF;
          IF NOT app.answer_dependencies(job.id,true) OR NOT EXISTS(SELECT 1 FROM app.model_configs c
            WHERE c.id=job.model_config_id AND c.workspace_id=job.workspace_id AND c.owner_user_id=job.owner_user_id
              AND c.enabled AND c.deleted_at IS NULL AND c.row_version=job.config_version) THEN
            UPDATE app.answer_generation_jobs SET status='invalidated',error_code='DEPENDENCIES_CHANGED' WHERE id=job.id;
            RETURN jsonb_build_object('skipped',true);
          END IF;
          UPDATE app.answer_generation_jobs SET status='running',attempts=1,lease_token=gen_random_uuid(),
            lease_until=clock_timestamp()+interval '3 minutes' WHERE id=job.id RETURNING * INTO job;
          RETURN (SELECT jsonb_build_object('id',job.id,'lease_token',job.lease_token,
            'provider',job.provider,'model',job.model,'key_ciphertext',c.key_ciphertext,'title',v.title,
            'evidence',(SELECT jsonb_agg(jsonb_build_object('label',e.label,'body',r.body,
                'metadata',dv.reference_metadata) ORDER BY e.ordinal)
              FROM app.answer_job_evidence e JOIN app.retrieval_chunks r ON r.id=e.chunk_id
              JOIN app.document_versions dv ON dv.id=e.document_version_id WHERE e.job_id=job.id))
            FROM app.model_configs c,app.question_versions v WHERE c.id=job.model_config_id AND v.id=job.question_version_id);
        END $$""",
      "finish_answer(uuid,uuid,jsonb,jsonb,text)": """CREATE FUNCTION app.finish_answer(
        p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
        DECLARE job app.answer_generation_jobs; aset uuid; av uuid; sec uuid; entry jsonb;
          evidence_label text; idx integer:=0; version integer; BEGIN
          -- Same lock order as API mutations: workspace, then task/answer rows.
          PERFORM w.id FROM app.workspaces w JOIN app.answer_generation_jobs j ON j.workspace_id=w.id
            WHERE j.id=p_id FOR UPDATE OF w;
          SELECT * INTO job FROM app.answer_generation_jobs WHERE id=p_id FOR UPDATE;
          IF job.id IS NULL OR job.status<>'running' OR job.lease_token IS DISTINCT FROM p_lease
            OR job.lease_until<clock_timestamp() THEN RETURN false; END IF;
          IF NOT app.answer_dependencies(job.id,true) OR NOT EXISTS(SELECT 1 FROM app.model_configs c
            WHERE c.id=job.model_config_id AND c.enabled AND c.deleted_at IS NULL AND c.row_version=job.config_version) THEN
            UPDATE app.answer_generation_jobs SET status='invalidated',error_code='DEPENDENCIES_CHANGED',
              usage=COALESCE(p_usage,'{}'),lease_token=NULL,lease_until=NULL WHERE id=p_id;
            RETURN false;
          END IF;
          IF p_error IS NOT NULL OR p_result IS NULL THEN
            UPDATE app.answer_generation_jobs SET status='failed',error_code=left(COALESCE(p_error,'ANSWER_INVALID'),80),
              usage=COALESCE(p_usage,'{}'),lease_token=NULL,lease_until=NULL WHERE id=p_id;
            RETURN true;
          END IF;
          IF jsonb_typeof(p_result)<>'object' OR octet_length(p_result::text)>131072
             OR COALESCE(p_result->>'coverage','') NOT IN ('complete','partial','insufficient')
             OR jsonb_typeof(p_result->'sections') IS DISTINCT FROM 'array'
             OR jsonb_array_length(p_result->'sections')>12 THEN RAISE EXCEPTION 'Invalid answer'; END IF;
          IF p_result->>'coverage'='insufficient' THEN
            IF jsonb_array_length(p_result->'sections')<>0 THEN RAISE EXCEPTION 'Invalid insufficient answer'; END IF;
            UPDATE app.answer_generation_jobs SET status='insufficient_evidence',error_code='INSUFFICIENT_EVIDENCE',
              usage=COALESCE(p_usage,'{}'),lease_token=NULL,lease_until=NULL WHERE id=p_id;
            RETURN true;
          END IF;
          SELECT id INTO aset FROM app.answer_sets WHERE workspace_id=job.workspace_id
            AND question_id=job.question_id AND context_key='general-v1' AND deleted_at IS NULL;
          IF aset IS NULL THEN
            INSERT INTO app.answer_sets(workspace_id,owner_user_id,question_workspace_id,question_id,audience_kind,context_key)
              VALUES(job.workspace_id,job.owner_user_id,job.workspace_id,job.question_id,'general','general-v1') RETURNING id INTO aset;
          END IF;
          SELECT COALESCE(max(version_no),0)+1 INTO version FROM app.answer_versions WHERE answer_set_id=aset;
          INSERT INTO app.answer_versions(workspace_id,answer_set_id,version_no,created_by,content_hash,
            question_workspace_id,question_id,question_version_id,generation_job_id,coverage,limitations)
            VALUES(job.workspace_id,aset,version,job.owner_user_id,md5(p_result::text),job.workspace_id,job.question_id,
              job.question_version_id,job.id,p_result->>'coverage',p_result->>'limitations') RETURNING id INTO av;
          FOR entry IN SELECT value FROM jsonb_array_elements(p_result->'sections') LOOP
            IF jsonb_typeof(entry->'evidence') IS DISTINCT FROM 'array' OR length(entry->>'body') NOT BETWEEN 1 AND 6000
              OR (entry->>'kind' NOT IN ('follow_up','limitations') AND jsonb_array_length(entry->'evidence')=0)
              THEN RAISE EXCEPTION 'Invalid answer section'; END IF;
            INSERT INTO app.answer_sections(workspace_id,answer_version_id,section_key,section_kind,ordinal,title,body,content_format)
              VALUES(job.workspace_id,av,'section-'||idx,entry->>'kind',idx,entry->>'title',entry->>'body','plain') RETURNING id INTO sec;
            FOR evidence_label IN SELECT jsonb_array_elements_text(entry->'evidence') LOOP
              IF NOT EXISTS(SELECT 1 FROM app.answer_job_evidence e WHERE e.job_id=job.id AND e.label=evidence_label)
                THEN RAISE EXCEPTION 'Unknown evidence'; END IF;
              INSERT INTO app.answer_citations(workspace_id,answer_version_id,answer_section_id,evidence_workspace_id,
                evidence_chunk_id,support_kind,verification_state)
                SELECT job.workspace_id,av,sec,job.workspace_id,e.chunk_id,'supports','pending'
                  FROM app.answer_job_evidence e WHERE e.job_id=job.id AND e.label=evidence_label;
            END LOOP;
            idx:=idx+1;
          END LOOP;
          UPDATE app.answer_sets SET current_version_id=current_version_id WHERE id=aset;
          UPDATE app.answer_generation_jobs SET status='succeeded',usage=COALESCE(p_usage,'{}'),
            lease_token=NULL,lease_until=NULL WHERE id=p_id;
          RETURN true;
        END $$""",
    }
    for signature, definition in functions.items():
        op.execute(definition)
        op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
        op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
        if signature.startswith(("claim_answer", "finish_answer")):
            op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_worker")
        elif not signature.startswith("answer_dependencies"):
            op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_app")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    op.execute(f"""CREATE POLICY private_answer_job ON app.answer_generation_jobs TO interviewflow_app
      USING({owner}) WITH CHECK({owner} AND app.library_question_visible(question_id))""")
    op.execute("GRANT SELECT,INSERT ON app.answer_generation_jobs TO interviewflow_app")
    op.execute("GRANT UPDATE(status,error_code) ON app.answer_generation_jobs TO interviewflow_app")
    for table in ("answer_job_sources", "answer_job_evidence"):
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        # Insertion happens before dependencies are complete; only owner's queued task can accept evidence.
        ownjob = f"""workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.answer_generation_jobs j
          WHERE j.id=job_id AND j.workspace_id={table}.workspace_id AND j.owner_user_id=app.request_user_id())"""
        op.execute(f"""CREATE POLICY answer_manifest_read ON app.{table} FOR SELECT TO interviewflow_app
          USING({ownjob})""")
        op.execute(f"""CREATE POLICY answer_manifest_insert ON app.{table} FOR INSERT TO interviewflow_app
          WITH CHECK({ownjob} AND EXISTS(SELECT 1 FROM app.answer_generation_jobs j WHERE j.id=job_id AND j.status='queued'))""")
        op.execute(f"""CREATE TRIGGER protect_content BEFORE UPDATE ON app.{table}
          FOR EACH ROW EXECUTE FUNCTION app.protect_version_content('')""")
    op.execute(f"""CREATE POLICY private_answer_set ON app.answer_sets TO interviewflow_app
      USING({owner} AND app.library_question_visible(question_id))
      WITH CHECK({owner} AND workspace_id=question_workspace_id AND app.library_question_visible(question_id))""")
    op.execute("GRANT SELECT,INSERT ON app.answer_sets TO interviewflow_app")
    op.execute("GRANT UPDATE(current_version_id) ON app.answer_sets TO interviewflow_app")
    op.execute("""CREATE POLICY private_answer_version ON app.answer_versions TO interviewflow_app
      USING(app.answer_visible(id))
      WITH CHECK(workspace_id=app.request_workspace_id() AND created_by=app.request_user_id()
        AND app.answer_job_visible(generation_job_id))""")
    op.execute("GRANT SELECT,INSERT ON app.answer_versions TO interviewflow_app")
    op.execute("GRANT UPDATE(review_state,reviewed_by,reviewed_at,withdrawn_at) ON app.answer_versions TO interviewflow_app")
    # Withdrawal must pass the post-update check even though SELECT stops exposing its body.
    op.execute("""CREATE POLICY withdraw_answer ON app.answer_versions FOR UPDATE TO interviewflow_app
      USING(app.answer_visible(id)) WITH CHECK(workspace_id=app.request_workspace_id()
        AND app.answer_job_visible(generation_job_id))""")
    for table in ("answer_sections", "answer_citations"):
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        op.execute(f"""CREATE POLICY private_answer_content ON app.{table} TO interviewflow_app
          USING(workspace_id=app.request_workspace_id() AND app.answer_visible(answer_version_id))
          WITH CHECK(workspace_id=app.request_workspace_id() AND app.answer_visible(answer_version_id))""")
    # Enforce the reference version manifest and citation ownership beyond API validation.
    op.execute("""CREATE FUNCTION app.check_answer_evidence() RETURNS trigger
      LANGUAGE plpgsql SET search_path=pg_catalog,app AS $$ BEGIN
      IF TG_TABLE_NAME='answer_job_evidence' THEN
        IF NOT EXISTS(SELECT 1 FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
          WHERE r.id=NEW.chunk_id AND r.workspace_id=NEW.workspace_id
            AND s.document_version_id=NEW.document_version_id AND s.extraction_job_id IS NULL)
          THEN RAISE EXCEPTION 'Evidence version mismatch'; END IF;
      ELSE
        IF NEW.evidence_workspace_id<>NEW.workspace_id OR NOT EXISTS(
          SELECT 1 FROM app.answer_versions v JOIN app.answer_job_evidence e ON e.job_id=v.generation_job_id
          WHERE v.id=NEW.answer_version_id AND v.workspace_id=NEW.workspace_id AND e.chunk_id=NEW.evidence_chunk_id)
          THEN RAISE EXCEPTION 'Citation outside task evidence'; END IF;
      END IF; RETURN NEW; END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.check_answer_evidence() FROM PUBLIC")
    for table in ("answer_job_evidence", "answer_citations"):
        op.execute(f"""CREATE TRIGGER check_answer_evidence BEFORE INSERT ON app.{table}
          FOR EACH ROW EXECUTE FUNCTION app.check_answer_evidence()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
