"""Private external embedding credentials and leased, version-bound indexing."""
from alembic import op

revision = "0013_embedding_jobs"
down_revision = "0012_answer_guards"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""INSERT INTO app.embedding_spaces(provider_code,model_identifier,dimensions,distance_metric,
      normalization,preprocessing_version,configuration_hash,status)
      VALUES('siliconflow','Qwen/Qwen3-Embedding-0.6B',1024,'cosine','client_l2',
        'reference_raw_v1','siliconflow-qwen3-0.6b-1024-raw-l2-v1','active')""")
    op.execute("ALTER TABLE app.embedding_spaces ADD UNIQUE(id,provider_code,model_identifier)")
    op.execute("""CREATE TABLE app.embedding_configs(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
      provider text NOT NULL,model text NOT NULL,embedding_space_id uuid NOT NULL,
      key_ciphertext text,key_hint text NOT NULL,enabled boolean NOT NULL DEFAULT true,deleted_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),UNIQUE(workspace_id,id),
      UNIQUE(workspace_id,id,embedding_space_id),
      FOREIGN KEY(embedding_space_id,provider,model) REFERENCES app.embedding_spaces(id,provider_code,model_identifier),
      CHECK(deleted_at IS NULL OR (NOT enabled AND key_ciphertext IS NULL)),
      CHECK(NOT enabled OR key_ciphertext IS NOT NULL))""")
    op.execute("""ALTER TABLE app.retrieval_indexes ADD COLUMN document_id uuid,ADD COLUMN document_version_id uuid,
      ADD FOREIGN KEY(workspace_id,document_id,document_version_id)
      REFERENCES app.document_versions(workspace_id,document_id,id),
      ADD CHECK((document_id IS NULL)=(document_version_id IS NULL)),
      ADD UNIQUE(workspace_id,id,document_id,document_version_id,embedding_space_id)""")
    op.execute("""CREATE TABLE app.embedding_jobs(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),document_id uuid NOT NULL,document_version_id uuid NOT NULL,
      embedding_config_id uuid NOT NULL,config_version bigint NOT NULL CHECK(config_version>0),
      embedding_space_id uuid NOT NULL,index_id uuid NOT NULL,
      client_request_id uuid NOT NULL,payload_hash text NOT NULL,
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed','cancelled','invalidated')),
      consent_at timestamptz NOT NULL DEFAULT now(),error_code text,
      lease_token uuid,lease_until timestamptz,
      usage jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(usage)='object'),
      created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
      UNIQUE(workspace_id,id),UNIQUE(workspace_id,id,document_version_id),
      UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,embedding_config_id,embedding_space_id)
        REFERENCES app.embedding_configs(workspace_id,id,embedding_space_id),
      FOREIGN KEY(workspace_id,index_id,document_id,document_version_id,embedding_space_id)
        REFERENCES app.retrieval_indexes(workspace_id,id,document_id,document_version_id,embedding_space_id))""")
    op.execute("""CREATE UNIQUE INDEX uq_embedding_active ON app.embedding_jobs(workspace_id,document_id)
      WHERE status IN ('queued','running')""")
    op.execute("CREATE INDEX ix_embedding_queue ON app.embedding_jobs(status,created_at,id)")
    op.execute("""CREATE TABLE app.embedding_job_items(
      workspace_id uuid NOT NULL,job_id uuid NOT NULL,document_version_id uuid NOT NULL,
      chunk_id uuid NOT NULL,content_hash text NOT NULL,ordinal integer NOT NULL CHECK(ordinal>=0),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded')),
      attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 1),
      PRIMARY KEY(workspace_id,job_id,chunk_id),UNIQUE(workspace_id,job_id,ordinal),
      FOREIGN KEY(workspace_id,job_id,document_version_id)
        REFERENCES app.embedding_jobs(workspace_id,id,document_version_id),
      FOREIGN KEY(workspace_id,chunk_id,content_hash) REFERENCES app.retrieval_chunks(workspace_id,id,content_hash))""")
    for table in ("embedding_configs", "embedding_jobs", "embedding_job_items"):
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"""CREATE POLICY embedding_executor ON app.{table} TO interviewflow_auth_executor
          USING(true) WITH CHECK(true)""")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    for table in ("embedding_configs", "embedding_jobs"):
        op.execute(f"CREATE POLICY embedding_owner ON app.{table} TO interviewflow_app USING({owner}) WITH CHECK({owner})")
        op.execute(f"CREATE TRIGGER bump_version BEFORE UPDATE ON app.{table} FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()")
    op.execute("""CREATE POLICY embedding_owner ON app.embedding_job_items TO interviewflow_app
      USING(EXISTS(SELECT 1 FROM app.embedding_jobs j WHERE j.id=job_id))
      WITH CHECK(EXISTS(SELECT 1 FROM app.embedding_jobs j WHERE j.id=job_id))""")
    op.execute("""GRANT UPDATE(name,key_ciphertext,key_hint,enabled,deleted_at)
      ON app.embedding_configs TO interviewflow_app""")
    op.execute("GRANT UPDATE(status,error_code) ON app.embedding_jobs TO interviewflow_app")
    for table in ("embedding_spaces", "retrieval_indexes", "retrieval_index_items", "chunk_embeddings"):
        op.execute(f"GRANT SELECT ON app.{table} TO interviewflow_app")
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"""CREATE POLICY embedding_executor ON app.{table} TO interviewflow_auth_executor
          USING(true) WITH CHECK(true)""")
    op.execute("""CREATE POLICY embedding_catalog ON app.embedding_spaces FOR SELECT TO interviewflow_app USING(true)""")
    op.execute("""CREATE POLICY embedding_owner ON app.retrieval_indexes FOR SELECT TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.documents d
        WHERE d.id=document_id AND d.document_kind='technical_reference' AND d.deleted_at IS NULL))""")
    op.execute("""CREATE POLICY embedding_owner ON app.retrieval_index_items FOR SELECT TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.retrieval_indexes i WHERE i.id=index_id)
        AND EXISTS(SELECT 1 FROM app.retrieval_chunks r WHERE r.id=chunk_id))""")
    op.execute("""CREATE POLICY embedding_owner ON app.chunk_embeddings FOR SELECT TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND EXISTS(SELECT 1 FROM app.retrieval_chunks r WHERE r.id=chunk_id))""")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    functions = {
        "embedding_eligible(uuid)": """CREATE FUNCTION app.embedding_eligible(p_id uuid) RETURNS boolean
          LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          SELECT EXISTS(SELECT 1 FROM app.embedding_jobs j
            JOIN app.app_users u ON u.id=j.owner_user_id AND u.status='active'
            JOIN app.workspaces w ON w.id=j.workspace_id AND w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
            JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.status='active' AND m.role='owner'
            JOIN app.documents d ON d.id=j.document_id AND d.workspace_id=w.id AND d.owner_user_id=u.id
              AND d.document_kind='technical_reference' AND d.deleted_at IS NULL AND d.license_state<>'revoked'
              AND d.publication_state<>'withdrawn' AND d.current_version_id=j.document_version_id
            JOIN app.document_versions v ON v.id=j.document_version_id AND v.content_status='available'
            JOIN app.embedding_configs c ON c.id=j.embedding_config_id AND c.owner_user_id=u.id
              AND c.workspace_id=w.id AND c.enabled AND c.deleted_at IS NULL AND c.row_version=j.config_version
            JOIN app.embedding_spaces e ON e.id=j.embedding_space_id AND e.status='active'
            WHERE j.id=p_id
              AND EXISTS(SELECT 1 FROM app.embedding_job_items t WHERE t.job_id=j.id)
              AND NOT EXISTS(SELECT 1 FROM app.embedding_job_items t
                JOIN app.retrieval_chunks r ON r.id=t.chunk_id
                JOIN app.document_segments s ON s.id=r.document_segment_id
                WHERE t.job_id=j.id AND (r.invalidated_at IS NOT NULL OR r.content_hash<>t.content_hash
                  OR s.document_version_id<>j.document_version_id OR s.extraction_job_id IS NOT NULL))) $$""",
        "new_embedding_index(uuid,uuid,uuid)": """CREATE FUNCTION app.new_embedding_index(p_doc uuid,p_version uuid,p_space uuid)
          RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE result uuid; wid uuid:=app.request_workspace_id(); BEGIN
            PERFORM id FROM app.workspaces WHERE id=wid FOR UPDATE;
            IF NOT EXISTS(SELECT 1 FROM app.documents d JOIN app.document_versions v ON v.document_id=d.id
              WHERE d.id=p_doc AND d.workspace_id=wid AND d.owner_user_id=app.request_user_id()
                AND v.id=p_version AND d.current_version_id=v.id AND d.document_kind='technical_reference'
                AND d.deleted_at IS NULL AND d.license_state<>'revoked' AND d.publication_state<>'withdrawn'
                AND v.content_status='available') OR NOT EXISTS(SELECT 1 FROM app.embedding_spaces WHERE id=p_space AND status='active')
              THEN RAISE EXCEPTION 'Unavailable embedding input'; END IF;
            INSERT INTO app.retrieval_indexes(workspace_id,corpus_key,purpose,embedding_space_id,chunking_profile,
              tokenizer_version,generation_no,state,source_watermark,document_id,document_version_id)
              SELECT wid,p_doc::text,'reference_answer',p_space,'reference_blocks_v1','technical_bigram_v1',
                COALESCE(max(generation_no),0)+1,'building',0,p_doc,p_version FROM app.retrieval_indexes
                WHERE workspace_id=wid AND corpus_key=p_doc::text RETURNING id INTO result;
            RETURN result;
          END $$""",
        "claim_embedding()": """CREATE FUNCTION app.claim_embedding() RETURNS jsonb
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.embedding_jobs; BEGIN
            UPDATE app.embedding_jobs SET status='failed',error_code='EMBEDDING_OUTCOME_UNKNOWN',lease_token=NULL,lease_until=NULL
              WHERE status='running' AND lease_until<clock_timestamp();
            SELECT * INTO job FROM app.embedding_jobs WHERE status='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
            IF job.id IS NULL THEN RETURN NULL; END IF;
            IF NOT app.embedding_eligible(job.id) THEN
              UPDATE app.embedding_jobs SET status='invalidated',error_code='DEPENDENCIES_CHANGED' WHERE id=job.id;
              RETURN jsonb_build_object('skipped',true);
            END IF;
            UPDATE app.embedding_jobs SET status='running',lease_token=gen_random_uuid(),
              lease_until=clock_timestamp()+interval '3 minutes' WHERE id=job.id RETURNING * INTO job;
            UPDATE app.embedding_job_items SET status='running',attempts=1 WHERE job_id=job.id AND chunk_id IN
              (SELECT chunk_id FROM app.embedding_job_items WHERE job_id=job.id AND status='queued' ORDER BY ordinal LIMIT 4);
            RETURN (SELECT jsonb_build_object('id',job.id,'lease_token',job.lease_token,'provider',c.provider,'model',c.model,
              'key_ciphertext',c.key_ciphertext,'items',COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'chunk_id',t.chunk_id,'body',r.body) ORDER BY t.ordinal) FROM app.embedding_job_items t
                JOIN app.retrieval_chunks r ON r.id=t.chunk_id WHERE t.job_id=job.id AND t.status='running'),'[]'::jsonb))
              FROM app.embedding_configs c WHERE c.id=job.embedding_config_id);
          END $$""",
        "finish_embedding(uuid,uuid,jsonb,jsonb,text)": """CREATE FUNCTION app.finish_embedding(
          p_id uuid,p_lease uuid,p_vectors jsonb,p_usage jsonb,p_error text) RETURNS boolean
          LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
          DECLARE job app.embedding_jobs; item record; n integer:=0; dims integer; BEGIN
            PERFORM w.id FROM app.workspaces w JOIN app.embedding_jobs j ON j.workspace_id=w.id WHERE j.id=p_id FOR UPDATE OF w;
            SELECT * INTO job FROM app.embedding_jobs WHERE id=p_id FOR UPDATE;
            IF job.id IS NULL OR job.status<>'running' OR job.lease_token IS DISTINCT FROM p_lease
              OR job.lease_until<clock_timestamp() THEN RETURN false; END IF;
            IF NOT app.embedding_eligible(p_id) THEN
              UPDATE app.embedding_jobs SET status='invalidated',error_code='DEPENDENCIES_CHANGED',
                lease_token=NULL,lease_until=NULL WHERE id=p_id; RETURN false;
            END IF;
            IF p_error IS NOT NULL THEN
              UPDATE app.embedding_jobs SET status='failed',error_code=left(p_error,80),
                lease_token=NULL,lease_until=NULL,usage=usage||jsonb_build_object('last_batch',COALESCE(p_usage,'{}')) WHERE id=p_id;
              UPDATE app.retrieval_indexes SET state='failed' WHERE id=job.index_id; RETURN true;
            END IF;
            IF jsonb_typeof(p_vectors) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors)<>
              (SELECT count(*) FROM app.embedding_job_items WHERE job_id=p_id AND status='running')
              OR octet_length(p_vectors::text)>524288 THEN RAISE EXCEPTION 'Invalid embedding batch'; END IF;
            SELECT dimensions INTO dims FROM app.embedding_spaces WHERE id=job.embedding_space_id;
            FOR item IN SELECT * FROM app.embedding_job_items WHERE job_id=p_id AND status='running' ORDER BY ordinal LOOP
              IF jsonb_typeof(p_vectors->n) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors->n)<>dims
                THEN RAISE EXCEPTION 'Invalid embedding dimensions'; END IF;
              INSERT INTO app.chunk_embeddings(workspace_id,chunk_id,embedding_space_id,dimensions,embedding,source_content_hash)
                VALUES(job.workspace_id,item.chunk_id,job.embedding_space_id,dims,(p_vectors->n)::text::public.vector,item.content_hash)
                ON CONFLICT(workspace_id,chunk_id,embedding_space_id) DO NOTHING;
              UPDATE app.embedding_job_items SET status='succeeded' WHERE job_id=p_id AND chunk_id=item.chunk_id;
              n:=n+1;
            END LOOP;
            UPDATE app.embedding_jobs SET status='queued',lease_token=NULL,lease_until=NULL,
              usage=jsonb_build_object('batches',COALESCE((usage->>'batches')::integer,0)+CASE WHEN n>0 THEN 1 ELSE 0 END,
                'reported_total_tokens',COALESCE((usage->>'reported_total_tokens')::bigint,0)+COALESCE((p_usage->>'total_tokens')::bigint,0),
                'token_usage_complete',COALESCE((usage->>'token_usage_complete')::boolean,true) AND (n=0 OR p_usage ? 'total_tokens'),
                'last_batch',COALESCE(p_usage,'{}')) WHERE id=p_id;
            IF NOT EXISTS(SELECT 1 FROM app.embedding_job_items WHERE job_id=p_id AND status<>'succeeded') THEN
              IF EXISTS(SELECT 1 FROM app.embedding_job_items t LEFT JOIN app.chunk_embeddings e
                ON e.workspace_id=t.workspace_id AND e.chunk_id=t.chunk_id AND e.embedding_space_id=job.embedding_space_id
                WHERE t.job_id=p_id AND e.chunk_id IS NULL) THEN RAISE EXCEPTION 'Incomplete index'; END IF;
              INSERT INTO app.retrieval_index_items(workspace_id,index_id,chunk_id)
                SELECT workspace_id,job.index_id,chunk_id FROM app.embedding_job_items WHERE job_id=p_id;
              UPDATE app.retrieval_indexes SET state='retired' WHERE workspace_id=job.workspace_id
                AND corpus_key=job.document_id::text AND state='active';
              UPDATE app.retrieval_indexes SET state='active',validated_at=now(),activated_at=now() WHERE id=job.index_id;
              UPDATE app.embedding_jobs SET status='succeeded' WHERE id=p_id;
            END IF;
            RETURN true;
          END $$""",
    }
    for signature, definition in functions.items():
        op.execute(definition)
        op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
        op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.new_embedding_index(uuid,uuid,uuid) TO interviewflow_app")
    op.execute("GRANT EXECUTE ON FUNCTION app.claim_embedding(),app.finish_embedding(uuid,uuid,jsonb,jsonb,text) TO interviewflow_worker")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")
    op.execute("""CREATE FUNCTION app.guard_embedding_task() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$ BEGIN
        IF current_user='interviewflow_app' THEN
          IF TG_OP='INSERT' THEN
            IF NEW.status<>'queued' OR NEW.lease_token IS NOT NULL OR NEW.lease_until IS NOT NULL
              OR NEW.usage<>'{}'::jsonb THEN RAISE EXCEPTION 'Invalid initial task'; END IF;
          ELSIF NEW.status<>'cancelled' OR OLD.status NOT IN ('queued','running','cancelled') THEN
            RAISE EXCEPTION 'Only cancellation is permitted';
          END IF;
        END IF; RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.guard_embedding_task() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_embedding_task BEFORE INSERT OR UPDATE ON app.embedding_jobs
      FOR EACH ROW EXECUTE FUNCTION app.guard_embedding_task()""")
    op.execute("""CREATE FUNCTION app.guard_embedding_item() RETURNS trigger LANGUAGE plpgsql
      SET search_path=pg_catalog,app AS $$ BEGIN
        IF NOT EXISTS(SELECT 1 FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
          WHERE r.id=NEW.chunk_id AND r.workspace_id=NEW.workspace_id AND s.document_version_id=NEW.document_version_id
            AND s.extraction_job_id IS NULL AND r.invalidated_at IS NULL AND r.chunking_profile='reference_blocks_v1')
          THEN RAISE EXCEPTION 'Invalid embedding source'; END IF;
        IF NEW.status<>'queued' AND NOT EXISTS(SELECT 1 FROM app.embedding_jobs j JOIN app.chunk_embeddings e
          ON e.embedding_space_id=j.embedding_space_id AND e.workspace_id=j.workspace_id
          WHERE j.id=NEW.job_id AND e.chunk_id=NEW.chunk_id AND e.source_content_hash=NEW.content_hash)
          THEN RAISE EXCEPTION 'Missing completed vector'; END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION app.guard_embedding_item() FROM PUBLIC")
    op.execute("""CREATE TRIGGER guard_embedding_item BEFORE INSERT ON app.embedding_job_items
      FOR EACH ROW EXECUTE FUNCTION app.guard_embedding_item()""")


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
