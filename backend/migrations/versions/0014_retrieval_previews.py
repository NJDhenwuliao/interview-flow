"""Durable private retrieval previews, immutable evidence and answer provenance."""
from alembic import op

revision = "0014_retrieval_previews"
down_revision = "0013_embedding_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE app.retrieval_previews(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),question_id uuid NOT NULL,question_version_id uuid NOT NULL,
      client_request_id uuid NOT NULL,payload_hash text NOT NULL,
      requested_strategy text NOT NULL CHECK(requested_strategy IN ('keyword','vector','hybrid')),
      effective_strategy text NOT NULL CHECK(effective_strategy IN ('keyword','vector','hybrid')),
      fallback_reason text,allow_keyword_fallback boolean NOT NULL DEFAULT false,
      embedding_config_id uuid,config_version bigint,embedding_space_id uuid,
      constraints jsonb NOT NULL CHECK(jsonb_typeof(constraints)='object'),query_terms text NOT NULL,
      retrieval_version text NOT NULL DEFAULT 'reference_rrf_v1',
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','ready','failed','invalidated')),
      consent_at timestamptz,error_code text,preview_hash text,
      expires_at timestamptz NOT NULL DEFAULT now()+interval '30 minutes',
      lease_token uuid,lease_until timestamptz,attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 1),
      character_count integer NOT NULL DEFAULT 0 CHECK(character_count BETWEEN 0 AND 12000),
      usage jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(usage)='object'),
      created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
      UNIQUE(workspace_id,id),UNIQUE(workspace_id,id,question_id,question_version_id),
      UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,question_id,question_version_id) REFERENCES app.question_versions(workspace_id,question_id,id),
      FOREIGN KEY(workspace_id,embedding_config_id,embedding_space_id)
        REFERENCES app.embedding_configs(workspace_id,id,embedding_space_id),
      CHECK((requested_strategy='keyword' AND num_nonnulls(embedding_config_id,config_version,embedding_space_id,consent_at)=0)
        OR (requested_strategy<>'keyword' AND num_nonnulls(embedding_config_id,config_version,embedding_space_id,consent_at)=4)),
      CHECK(effective_strategy=requested_strategy OR
        (requested_strategy='hybrid' AND effective_strategy='keyword' AND allow_keyword_fallback AND fallback_reason IS NOT NULL)),
      CHECK(status<>'ready' OR preview_hash ~ '^[0-9a-f]{64}$'))""")
    op.execute("CREATE INDEX ix_preview_queue ON app.retrieval_previews(status,created_at,id)")
    op.execute("""CREATE TABLE app.retrieval_preview_sources(
      workspace_id uuid NOT NULL,preview_id uuid NOT NULL,document_id uuid NOT NULL,document_version_id uuid NOT NULL,index_id uuid,
      PRIMARY KEY(workspace_id,preview_id,document_version_id),
      FOREIGN KEY(workspace_id,preview_id) REFERENCES app.retrieval_previews(workspace_id,id),
      FOREIGN KEY(workspace_id,document_id,document_version_id) REFERENCES app.document_versions(workspace_id,document_id,id),
      FOREIGN KEY(workspace_id,index_id) REFERENCES app.retrieval_indexes(workspace_id,id))""")
    op.execute("""CREATE TABLE app.retrieval_preview_evidence(
      workspace_id uuid NOT NULL,preview_id uuid NOT NULL,document_version_id uuid NOT NULL,chunk_id uuid NOT NULL,
      content_hash text NOT NULL,label text NOT NULL CHECK(label ~ '^E[1-8]$'),
      ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 7),score real NOT NULL,
      PRIMARY KEY(workspace_id,preview_id,chunk_id),UNIQUE(workspace_id,preview_id,label),UNIQUE(workspace_id,preview_id,ordinal),
      FOREIGN KEY(workspace_id,preview_id,document_version_id)
        REFERENCES app.retrieval_preview_sources(workspace_id,preview_id,document_version_id),
      FOREIGN KEY(workspace_id,chunk_id,content_hash) REFERENCES app.retrieval_chunks(workspace_id,id,content_hash))""")
    op.execute("""ALTER TABLE app.answer_generation_jobs ADD COLUMN retrieval_preview_id uuid,
      ADD FOREIGN KEY(workspace_id,retrieval_preview_id,question_id,question_version_id)
        REFERENCES app.retrieval_previews(workspace_id,id,question_id,question_version_id)""")
    for table in ("retrieval_previews", "retrieval_preview_sources", "retrieval_preview_evidence"):
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON app.{table} TO interviewflow_app")
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY preview_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
    op.execute("GRANT INSERT ON app.retrieval_previews,app.retrieval_preview_sources TO interviewflow_app")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    op.execute(f"CREATE POLICY preview_owner ON app.retrieval_previews TO interviewflow_app USING({owner}) WITH CHECK({owner})")
    op.execute("""CREATE TRIGGER bump_version BEFORE UPDATE ON app.retrieval_previews
      FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    # These checks do not depend on an API session: the worker has only a task ID and lease.
    functions = {
        "preview_dependencies(uuid)": """CREATE FUNCTION app.preview_dependencies(p_id uuid) RETURNS boolean
          LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT EXISTS(SELECT 1 FROM app.retrieval_previews p
            JOIN app.app_users u ON u.id=p.owner_user_id AND u.status='active'
            JOIN app.workspaces w ON w.id=p.workspace_id AND w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
            JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.status='active' AND m.role='owner'
            JOIN app.questions q ON q.id=p.question_id AND q.workspace_id=w.id AND q.owner_user_id=u.id
              AND q.status='approved' AND q.deleted_at IS NULL AND q.current_version_id=p.question_version_id
            WHERE p.id=p_id
            AND EXISTS(SELECT 1 FROM app.occurrence_question_links l
              JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.workspace_id=w.id AND o.review_state='approved' AND o.invalidated_at IS NULL
              JOIN app.extraction_jobs x ON x.id=o.extraction_job_id AND x.status='approved' AND x.owner_user_id=u.id
              JOIN app.documents d ON d.id=x.document_id AND d.deleted_at IS NULL AND d.current_version_id=x.document_version_id
                AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
              JOIN app.document_versions v ON v.id=x.document_version_id AND v.content_status='available'
              WHERE l.question_id=q.id AND l.workspace_id=w.id AND l.question_workspace_id=w.id
                AND l.status='accepted' AND l.valid_to IS NULL)
            AND NOT EXISTS(SELECT 1 FROM app.retrieval_preview_sources s
              JOIN app.documents d ON d.id=s.document_id JOIN app.document_versions v ON v.id=s.document_version_id
              WHERE s.preview_id=p.id AND (d.workspace_id<>w.id OR d.owner_user_id<>u.id OR d.document_kind<>'technical_reference'
                OR d.deleted_at IS NOT NULL OR d.license_state='revoked' OR d.publication_state='withdrawn'
                OR v.content_status<>'available' OR d.current_version_id<>v.id
                OR (p.effective_strategy<>'keyword' AND NOT EXISTS(SELECT 1 FROM app.retrieval_indexes i
                  WHERE i.id=s.index_id AND i.document_version_id=v.id AND i.embedding_space_id=p.embedding_space_id
                    AND i.state IN ('active','retired')))))
            AND (p.effective_strategy='keyword' OR EXISTS(SELECT 1 FROM app.embedding_spaces e
              WHERE e.id=p.embedding_space_id AND e.status='active'))
            AND NOT EXISTS(SELECT 1 FROM app.retrieval_preview_evidence e JOIN app.retrieval_chunks r ON r.id=e.chunk_id
              JOIN app.document_segments s ON s.id=r.document_segment_id
              WHERE e.preview_id=p.id AND (r.invalidated_at IS NOT NULL OR s.document_version_id<>e.document_version_id
                OR r.content_hash<>e.content_hash))) $$""",
        "preview_visible(uuid)": """CREATE FUNCTION app.preview_visible(p_id uuid) RETURNS boolean
          LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT EXISTS(SELECT 1 FROM app.retrieval_previews p WHERE p.id=p_id
            AND p.workspace_id=app.request_workspace_id() AND p.owner_user_id=app.request_user_id()
            AND app.preview_dependencies(p.id)) $$""",
        "claim_preview()": """CREATE FUNCTION app.claim_preview() RETURNS jsonb
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.retrieval_previews; BEGIN
            UPDATE app.retrieval_previews SET status='failed',error_code='EMBEDDING_OUTCOME_UNKNOWN',
              lease_token=NULL,lease_until=NULL WHERE status='running' AND lease_until<clock_timestamp();
            SELECT * INTO job FROM app.retrieval_previews WHERE status='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
            IF job.id IS NULL THEN RETURN NULL; END IF;
            IF job.expires_at<clock_timestamp() OR NOT app.preview_dependencies(job.id)
              OR (job.effective_strategy<>'keyword' AND NOT EXISTS(SELECT 1 FROM app.embedding_configs c
                WHERE c.id=job.embedding_config_id AND c.enabled AND c.deleted_at IS NULL AND c.row_version=job.config_version)) THEN
              UPDATE app.retrieval_previews SET status='invalidated',error_code='DEPENDENCIES_CHANGED' WHERE id=job.id;
              RETURN jsonb_build_object('skipped',true);
            END IF;
            UPDATE app.retrieval_previews SET status='running',attempts=1,lease_token=gen_random_uuid(),
              lease_until=clock_timestamp()+interval '3 minutes' WHERE id=job.id RETURNING * INTO job;
            RETURN (SELECT jsonb_build_object('id',job.id,'lease_token',job.lease_token,'strategy',job.effective_strategy,
              'title',v.title,'provider',c.provider,'model',c.model,'key_ciphertext',
              CASE WHEN job.effective_strategy<>'keyword' THEN c.key_ciphertext ELSE NULL END)
              FROM app.question_versions v LEFT JOIN app.embedding_configs c ON c.id=job.embedding_config_id
              WHERE v.id=job.question_version_id);
          END $$""",
        "preview_candidates(uuid,uuid,text)": """CREATE FUNCTION app.preview_candidates(p_id uuid,p_lease uuid,p_vector text)
          RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.retrieval_previews; query_vector public.vector; result jsonb; BEGIN
            SELECT * INTO job FROM app.retrieval_previews WHERE id=p_id AND status='running'
              AND lease_token=p_lease AND lease_until>clock_timestamp() AND expires_at>clock_timestamp();
            IF job.id IS NULL OR NOT app.preview_dependencies(p_id) THEN RETURN NULL; END IF;
            IF job.effective_strategy<>'keyword' THEN
              query_vector:=p_vector::public.vector;
              IF query_vector IS NULL OR public.vector_dims(query_vector)<>1024 OR public.vector_norm(query_vector)=0
                THEN RAISE EXCEPTION 'Invalid query vector'; END IF;
            END IF;
            WITH allowed AS (
              SELECT r.id AS chunk_id,r.body,r.content_hash,r.ordinal,r.source_char_start,r.source_char_end,
                v.id AS document_version_id,v.document_id,v.version_no,v.title_snapshot AS title,
                v.reference_metadata AS metadata,r.search_terms,s.index_id
              FROM app.retrieval_preview_sources s JOIN app.document_versions v ON v.id=s.document_version_id
              JOIN app.document_segments ds ON ds.document_version_id=v.id
              JOIN app.retrieval_chunks r ON r.document_segment_id=ds.id
              WHERE s.preview_id=p_id AND r.invalidated_at IS NULL AND r.chunking_profile='reference_blocks_v1'
                AND r.tokenizer_version='technical_bigram_v1' AND ds.extraction_job_id IS NULL
            ), keyword AS (
              SELECT a.*,ts_rank_cd(search_terms,to_tsquery('simple',job.query_terms))::double precision AS score
              FROM allowed a WHERE job.effective_strategy IN ('keyword','hybrid') AND job.query_terms<>''
                AND search_terms @@ to_tsquery('simple',job.query_terms)
              ORDER BY score DESC,document_version_id,ordinal,chunk_id LIMIT 40
            ), semantic AS (
              SELECT a.*, (1-(e.embedding OPERATOR(public.<=>) query_vector))::double precision AS score
              FROM allowed a JOIN app.retrieval_index_items i ON i.index_id=a.index_id AND i.chunk_id=a.chunk_id
              JOIN app.chunk_embeddings e ON e.workspace_id=job.workspace_id AND e.chunk_id=a.chunk_id
                AND e.embedding_space_id=job.embedding_space_id AND e.source_content_hash=a.content_hash
              WHERE job.effective_strategy IN ('vector','hybrid')
              ORDER BY score DESC,document_version_id,ordinal,chunk_id LIMIT 40
            )
            SELECT jsonb_build_object('keyword',COALESCE((SELECT jsonb_agg(to_jsonb(k)-'search_terms') FROM keyword k),'[]'),
              'vector',COALESCE((SELECT jsonb_agg(to_jsonb(s)-'search_terms') FROM semantic s),'[]')) INTO result;
            RETURN result;
          END $$""",
        "finish_preview(uuid,uuid,jsonb,text,jsonb,text)": """CREATE FUNCTION app.finish_preview(
          p_id uuid,p_lease uuid,p_evidence jsonb,p_hash text,p_usage jsonb,p_error text) RETURNS boolean
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.retrieval_previews; item jsonb; idx integer:=0; chars integer:=0; chunk record; BEGIN
            PERFORM w.id FROM app.workspaces w JOIN app.retrieval_previews p ON p.workspace_id=w.id WHERE p.id=p_id FOR UPDATE OF w;
            SELECT * INTO job FROM app.retrieval_previews WHERE id=p_id FOR UPDATE;
            IF job.id IS NULL OR job.status<>'running' OR job.lease_token IS DISTINCT FROM p_lease
              OR job.lease_until<clock_timestamp() THEN RETURN false; END IF;
            IF job.expires_at<clock_timestamp() OR NOT app.preview_dependencies(p_id)
              OR (job.effective_strategy<>'keyword' AND NOT EXISTS(SELECT 1 FROM app.embedding_configs c
                WHERE c.id=job.embedding_config_id AND c.enabled AND c.deleted_at IS NULL AND c.row_version=job.config_version)) THEN
              UPDATE app.retrieval_previews SET status='invalidated',error_code='DEPENDENCIES_CHANGED',
                usage=COALESCE(p_usage,'{}'),lease_token=NULL,lease_until=NULL WHERE id=p_id; RETURN false;
            END IF;
            IF p_error IS NOT NULL THEN
              UPDATE app.retrieval_previews SET status='failed',error_code=left(p_error,80),usage=COALESCE(p_usage,'{}'),
                lease_token=NULL,lease_until=NULL WHERE id=p_id; RETURN true;
            END IF;
            IF jsonb_typeof(p_evidence) IS DISTINCT FROM 'array' OR jsonb_array_length(p_evidence)>8
              OR octet_length(p_evidence::text)>32768 OR p_hash IS NULL OR p_hash !~ '^[0-9a-f]{64}$'
              THEN RAISE EXCEPTION 'Invalid preview evidence'; END IF;
            FOR item IN SELECT value FROM jsonb_array_elements(p_evidence) LOOP
              SELECT r.*,s.document_version_id INTO chunk FROM app.retrieval_chunks r
                JOIN app.document_segments s ON s.id=r.document_segment_id
                JOIN app.retrieval_preview_sources ps ON ps.document_version_id=s.document_version_id AND ps.preview_id=p_id
                WHERE r.id=(item->>'chunk_id')::uuid AND r.workspace_id=job.workspace_id AND r.invalidated_at IS NULL
                  AND r.content_hash=item->>'content_hash' AND s.extraction_job_id IS NULL;
              IF chunk.id IS NULL OR EXISTS(SELECT 1 FROM app.retrieval_preview_evidence e
                WHERE e.preview_id=p_id AND e.content_hash=chunk.content_hash) THEN RAISE EXCEPTION 'Invalid evidence'; END IF;
              chars:=chars+length(chunk.body);
              INSERT INTO app.retrieval_preview_evidence(workspace_id,preview_id,document_version_id,chunk_id,
                content_hash,label,ordinal,score) VALUES(job.workspace_id,p_id,chunk.document_version_id,chunk.id,
                chunk.content_hash,'E'||(idx+1),idx,(item->>'score')::real);
              idx:=idx+1;
            END LOOP;
            UPDATE app.retrieval_previews SET status='ready',preview_hash=p_hash,character_count=chars,
              usage=COALESCE(p_usage,'{}'),lease_token=NULL,lease_until=NULL WHERE id=p_id;
            RETURN true;
          END $$""",
    }
    for signature, definition in functions.items():
        op.execute(definition)
        op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
        op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.preview_visible(uuid) TO interviewflow_app")
    op.execute("""GRANT EXECUTE ON FUNCTION app.claim_preview(),app.preview_candidates(uuid,uuid,text),
      app.finish_preview(uuid,uuid,jsonb,text,jsonb,text) TO interviewflow_worker""")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")
    for table in ("retrieval_preview_sources", "retrieval_preview_evidence"):
        op.execute(f"""CREATE POLICY preview_owner ON app.{table} FOR SELECT TO interviewflow_app
          USING(workspace_id=app.request_workspace_id() AND app.preview_visible(preview_id))""")
    op.execute("""CREATE POLICY preview_insert ON app.retrieval_preview_sources FOR INSERT TO interviewflow_app
      WITH CHECK(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.retrieval_previews p
        WHERE p.id=preview_id AND p.status='queued'))""")
    op.execute("""CREATE TRIGGER preview_technical_source BEFORE INSERT ON app.retrieval_preview_sources
      FOR EACH ROW EXECUTE FUNCTION app.guard_answer_manifest()""")
    op.execute("""CREATE FUNCTION app.guard_preview_initial() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$ BEGIN
        IF NEW.status<>'queued' OR NEW.preview_hash IS NOT NULL OR NEW.lease_token IS NOT NULL
          OR NEW.lease_until IS NOT NULL OR NEW.attempts<>0 OR NEW.character_count<>0 OR NEW.usage<>'{}'::jsonb
          THEN RAISE EXCEPTION 'Invalid initial preview'; END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.guard_preview_initial() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_preview_initial BEFORE INSERT ON app.retrieval_previews
      FOR EACH ROW EXECUTE FUNCTION app.guard_preview_initial()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
