"""Private images, durable recognition and explicitly labelled automatic publication."""
from alembic import op
from sqlalchemy import text

revision = "0017_image_imports"
down_revision = "0016_openai_compatible"
branch_labels = None
depends_on = None


def function(signature, body, grantee="interviewflow_worker"):
    op.execute(body)
    op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
    op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    if grantee:
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO {grantee}")


def upgrade():
    op.execute("""ALTER TABLE app.model_configs
      ADD COLUMN purpose text NOT NULL DEFAULT 'chat' CHECK(purpose IN ('chat','vision')),
      ADD COLUMN json_mode boolean NOT NULL DEFAULT true,
      ADD CHECK(purpose<>'vision' OR provider='openai_compatible')""")
    op.execute("DROP INDEX app.uq_default_model")
    op.execute("""CREATE UNIQUE INDEX uq_default_model ON app.model_configs(workspace_id,owner_user_id,purpose)
      WHERE is_default AND deleted_at IS NULL""")
    op.execute("GRANT UPDATE(json_mode) ON app.model_configs TO interviewflow_app")
    op.execute("""ALTER TABLE app.assets ADD COLUMN display_key text, ADD COLUMN storage_cleared_at timestamptz,
      ADD COLUMN client_request_id uuid,
      ADD UNIQUE(workspace_id,owner_user_id,client_request_id)""")
    op.execute("""ALTER TABLE app.extraction_jobs ADD COLUMN review_origin text NOT NULL DEFAULT 'manual'
      CHECK(review_origin IN ('manual','automatic')), ADD COLUMN automatic_at timestamptz""")
    op.execute("GRANT UPDATE(review_origin) ON app.extraction_jobs TO interviewflow_app")
    op.execute("""ALTER TABLE app.target_profile_versions DROP CONSTRAINT target_profile_versions_origin_kind_check,
      ADD CHECK(origin_kind IN ('user_input','extraction_review','copied_goal','extraction_auto'))""")
    op.execute("""CREATE TABLE app.image_imports(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
      owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
      title text NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
      supplemental_text text NOT NULL DEFAULT '' CHECK(length(supplemental_text)<=5000),
      mode text NOT NULL CHECK(mode IN ('automatic','review')), is_demo boolean NOT NULL DEFAULT false,
      vision_config_id uuid NOT NULL, vision_config_version bigint NOT NULL,
      chat_config_id uuid NOT NULL, chat_config_version bigint NOT NULL,
      client_request_id uuid NOT NULL, payload_hash text NOT NULL,
      consent_at timestamptz NOT NULL DEFAULT now(),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','recognizing','extracting','needs_review','failed','cancelled')),
      document_id uuid, extraction_job_id uuid, duplicate_document_id uuid,
      warnings jsonb NOT NULL DEFAULT '[]' CHECK(jsonb_typeof(warnings)='array'),
      error_code text, deleted_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
      row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0),
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,owner_user_id,client_request_id),
      FOREIGN KEY(workspace_id,vision_config_id) REFERENCES app.model_configs(workspace_id,id),
      FOREIGN KEY(workspace_id,chat_config_id) REFERENCES app.model_configs(workspace_id,id),
      FOREIGN KEY(workspace_id,document_id) REFERENCES app.documents(workspace_id,id),
      FOREIGN KEY(workspace_id,duplicate_document_id) REFERENCES app.documents(workspace_id,id),
      FOREIGN KEY(workspace_id,extraction_job_id) REFERENCES app.extraction_jobs(workspace_id,id)
    )""")
    op.execute("""CREATE TABLE app.image_import_items(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
      import_id uuid NOT NULL, asset_id uuid NOT NULL,
      ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 9),
      status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed')),
      attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3),
      lease_token uuid, lease_until timestamptz, error_code text,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,id), UNIQUE(workspace_id,import_id,ordinal), UNIQUE(workspace_id,import_id,asset_id),
      FOREIGN KEY(workspace_id,import_id) REFERENCES app.image_imports(workspace_id,id),
      FOREIGN KEY(workspace_id,asset_id) REFERENCES app.assets(workspace_id,id)
    )""")
    op.execute("""CREATE TABLE app.image_recognition_results(
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL, item_id uuid NOT NULL,
      attempt integer NOT NULL CHECK(attempt BETWEEN 1 AND 3),
      text_content text, warnings jsonb NOT NULL DEFAULT '[]', usage jsonb NOT NULL DEFAULT '{}',
      error_code text, model_identifier text NOT NULL, prompt_version text NOT NULL DEFAULT 'image-transcription-v1',
      schema_version integer NOT NULL DEFAULT 1 CHECK(schema_version=1),
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,item_id,attempt),
      CHECK(text_content IS NULL OR length(text_content)<=20000),
      CHECK(jsonb_typeof(warnings)='array'), CHECK(jsonb_typeof(usage)='object'),
      FOREIGN KEY(workspace_id,item_id) REFERENCES app.image_import_items(workspace_id,id)
    )""")
    op.execute("CREATE INDEX ix_image_import_queue ON app.image_imports(status,created_at)")
    op.execute("CREATE INDEX ix_image_import_items ON app.image_import_items(import_id,ordinal)")
    owner = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
    op.execute("GRANT SELECT,INSERT ON app.assets,app.document_asset_links TO interviewflow_app")
    op.execute("GRANT UPDATE(deleted_at) ON app.assets TO interviewflow_app")
    # Tombstones remain visible for deletion replay; bytes have their own authorized access check.
    op.execute(f"CREATE POLICY image_asset_owner ON app.assets TO interviewflow_app USING({owner}) WITH CHECK({owner})")
    op.execute("""CREATE POLICY image_document_links ON app.document_asset_links TO interviewflow_app
      USING(EXISTS(SELECT 1 FROM app.document_versions v WHERE v.id=document_version_id
        AND v.workspace_id=document_asset_links.workspace_id))
      WITH CHECK(EXISTS(SELECT 1 FROM app.document_versions v WHERE v.id=document_version_id
        AND v.workspace_id=document_asset_links.workspace_id) AND EXISTS(
        SELECT 1 FROM app.assets a WHERE a.id=asset_id AND a.workspace_id=document_asset_links.workspace_id
        AND a.deleted_at IS NULL AND a.scan_state='clean'))""")
    op.execute("""CREATE POLICY image_transcript_read ON app.document_segments FOR SELECT TO interviewflow_app
      USING(workspace_id=app.request_workspace_id() AND parser_version='image-transcription-v1'
        AND extraction_job_id IS NULL AND EXISTS(SELECT 1 FROM app.document_versions v
          WHERE v.workspace_id=document_segments.workspace_id AND v.id=document_version_id)
        AND EXISTS(SELECT 1 FROM app.assets a WHERE a.id=asset_id AND a.deleted_at IS NULL))""")
    for table in ("image_imports", "image_import_items", "image_recognition_results"):
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_app")
        op.execute(f"GRANT SELECT,INSERT,UPDATE ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY image_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
    op.execute(f"""CREATE POLICY image_import_owner ON app.image_imports TO interviewflow_app
      USING({owner}) WITH CHECK({owner})""")
    for table in ("image_import_items", "image_recognition_results"):
        parent = ("EXISTS(SELECT 1 FROM app.image_imports j WHERE j.id=import_id AND j.deleted_at IS NULL)"
                  if table == "image_import_items" else
                  "EXISTS(SELECT 1 FROM app.image_import_items i WHERE i.id=item_id)")
        op.execute(f"""CREATE POLICY image_child_owner ON app.{table} TO interviewflow_app
          USING(workspace_id=app.request_workspace_id() AND {parent})
          WITH CHECK(workspace_id=app.request_workspace_id() AND {parent})""")
    op.execute("""CREATE TRIGGER bump_version BEFORE UPDATE ON app.image_imports
      FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()""")
    op.execute("""CREATE TRIGGER protect_content BEFORE UPDATE ON app.image_recognition_results
      FOR EACH ROW EXECUTE FUNCTION app.protect_version_content('')""")
    op.execute("GRANT UPDATE(status,error_code,deleted_at) ON app.image_imports TO interviewflow_app")
    op.execute("GRANT UPDATE(status,error_code,lease_token,lease_until) ON app.image_import_items TO interviewflow_app")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    # Credential/owner rechecks use the established NOLOGIN executor, never direct Worker table grants.
    for table in ("assets", "document_asset_links", "document_versions", "documents"):
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY image_write_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
    op.execute("GRANT UPDATE(current_version_id) ON app.documents TO interviewflow_auth_executor")
    op.execute("GRANT UPDATE(deleted_at,storage_cleared_at) ON app.assets TO interviewflow_auth_executor")
    op.execute("GRANT INSERT ON app.extraction_jobs TO interviewflow_auth_executor")
    op.execute("GRANT UPDATE(content_revision) ON app.workspaces TO interviewflow_auth_executor")
    function("image_import_eligible(uuid)", """CREATE FUNCTION app.image_import_eligible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.image_imports j
        JOIN app.app_users u ON u.id=j.owner_user_id AND u.status='active'
        JOIN app.workspaces w ON w.id=j.workspace_id AND w.owner_user_id=u.id AND w.kind='personal' AND w.status='active'
        JOIN app.workspace_memberships m ON m.workspace_id=w.id AND m.user_id=u.id AND m.role='owner' AND m.status='active'
        JOIN app.model_configs v ON v.id=j.vision_config_id AND v.workspace_id=w.id AND v.owner_user_id=u.id
          AND v.purpose='vision' AND v.enabled AND v.deleted_at IS NULL AND v.row_version=j.vision_config_version
        JOIN app.model_configs c ON c.id=j.chat_config_id AND c.workspace_id=w.id AND c.owner_user_id=u.id
          AND c.purpose='chat' AND c.enabled AND c.deleted_at IS NULL AND c.row_version=j.chat_config_version
        WHERE j.id=p_id AND j.deleted_at IS NULL AND j.status<>'cancelled'
          AND NOT EXISTS(SELECT 1 FROM app.image_import_items i JOIN app.assets a ON a.id=i.asset_id
            WHERE i.import_id=j.id AND (a.deleted_at IS NOT NULL OR a.scan_state<>'clean' OR a.owner_user_id<>u.id))) $$""", None)
    function("image_retry_eligible(uuid)", """CREATE FUNCTION app.image_retry_eligible(p_id uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.image_imports j WHERE j.id=p_id AND j.owner_user_id=app.request_user_id()
        AND j.workspace_id=app.request_workspace_id() AND j.status='failed' AND app.image_import_eligible(j.id)
        AND EXISTS(SELECT 1 FROM app.image_import_items i WHERE i.import_id=j.id AND i.status='failed')
        AND NOT EXISTS(SELECT 1 FROM app.image_import_items i WHERE i.import_id=j.id AND i.status='failed' AND i.attempt>=3)) $$""",
        "interviewflow_app")
    function("image_cleanup_batch()", """CREATE FUNCTION app.image_cleanup_batch() RETURNS jsonb
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
        UPDATE app.assets a SET deleted_at=now() WHERE a.storage_backend='local' AND a.display_key IS NOT NULL
          AND a.deleted_at IS NULL AND a.created_at<now()-interval '24 hours'
          AND NOT EXISTS(SELECT 1 FROM app.image_import_items i WHERE i.asset_id=a.id)
          AND NOT EXISTS(SELECT 1 FROM app.document_asset_links l WHERE l.asset_id=a.id);
        RETURN (SELECT COALESCE(jsonb_agg(to_jsonb(rows)),'[]') FROM (
          SELECT id,object_key,display_key FROM app.assets WHERE deleted_at IS NOT NULL
            AND storage_cleared_at IS NULL AND storage_backend='local' AND display_key IS NOT NULL
          ORDER BY deleted_at,id LIMIT 20) rows);
      END $$""")
    function("finish_image_cleanup(uuid)", """CREATE FUNCTION app.finish_image_cleanup(p_id uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
        UPDATE app.assets SET storage_cleared_at=now() WHERE id=p_id AND deleted_at IS NOT NULL
          AND storage_backend='local' AND display_key IS NOT NULL AND storage_cleared_at IS NULL;
        RETURN FOUND;
      END $$""")
    function("claim_image_recognition()", """CREATE FUNCTION app.claim_image_recognition() RETURNS jsonb
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE j app.image_imports; i app.image_import_items; BEGIN
        UPDATE app.image_import_items SET status='failed',error_code='MODEL_OUTCOME_UNKNOWN',
          lease_token=NULL,lease_until=NULL WHERE status='running' AND lease_until<clock_timestamp();
        UPDATE app.image_imports imp0 SET status='failed',error_code='MODEL_OUTCOME_UNKNOWN'
          WHERE status='recognizing' AND EXISTS(SELECT 1 FROM app.image_import_items item0
            WHERE item0.import_id=imp0.id AND item0.status='failed');
        SELECT * INTO j FROM app.image_imports WHERE status IN ('queued','recognizing') AND deleted_at IS NULL
          AND NOT EXISTS(SELECT 1 FROM app.image_import_items item0 WHERE item0.import_id=image_imports.id AND item0.status='running')
          ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
        IF j.id IS NULL THEN RETURN NULL; END IF;
        IF NOT app.image_import_eligible(j.id) THEN
          UPDATE app.image_imports SET status='failed',error_code='SOURCE_OR_CONFIG_CHANGED' WHERE id=j.id;
          RETURN jsonb_build_object('skipped',true);
        END IF;
        SELECT * INTO i FROM app.image_import_items WHERE import_id=j.id AND status='queued'
          ORDER BY ordinal FOR UPDATE LIMIT 1;
        IF i.id IS NULL THEN RETURN NULL; END IF;
        UPDATE app.image_imports SET status='recognizing' WHERE id=j.id;
        UPDATE app.image_import_items SET status='running',attempt=attempt+1,lease_token=gen_random_uuid(),
          lease_until=clock_timestamp()+interval '3 minutes' WHERE id=i.id RETURNING * INTO i;
        RETURN (SELECT jsonb_build_object('id',i.id,'lease_token',i.lease_token,'import_id',j.id,
          'display_key',a.display_key,'provider',c.provider,'model',c.model,'base_url',c.base_url,
          'json_mode',c.json_mode,'key_ciphertext',c.key_ciphertext)
          FROM app.assets a,app.model_configs c WHERE a.id=i.asset_id AND c.id=j.vision_config_id);
      END $$""")
    function("finish_image_recognition(uuid,uuid,jsonb,jsonb,text)", """CREATE FUNCTION app.finish_image_recognition(
      p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE j app.image_imports; i app.image_import_items; body text; vid uuid; did uuid;
        eid uuid; duplicate_id uuid; warn jsonb; c app.model_configs; BEGIN
        PERFORM w.id FROM app.workspaces w JOIN app.image_imports j0 ON j0.workspace_id=w.id
          JOIN app.image_import_items i0 ON i0.import_id=j0.id WHERE i0.id=p_id FOR UPDATE OF w;
        SELECT j0.* INTO j FROM app.image_imports j0 JOIN app.image_import_items i0 ON i0.import_id=j0.id
          WHERE i0.id=p_id FOR UPDATE OF j0;
        SELECT * INTO i FROM app.image_import_items WHERE id=p_id FOR UPDATE;
        IF i.id IS NULL OR i.status<>'running' OR i.lease_token IS DISTINCT FROM p_lease
          OR i.lease_until<clock_timestamp() OR j.status NOT IN ('queued','recognizing') THEN RETURN false; END IF;
        IF NOT app.image_import_eligible(j.id) THEN p_error:='SOURCE_OR_CONFIG_CHANGED'; p_result:=NULL; END IF;
        IF p_result IS NOT NULL AND (jsonb_typeof(p_result) IS DISTINCT FROM 'object'
          OR p_result->>'schema_version' IS DISTINCT FROM '1' OR jsonb_typeof(p_result->'warnings') IS DISTINCT FROM 'array'
          OR jsonb_typeof(p_result->'text') IS DISTINCT FROM 'string'
          OR length(p_result->>'text')>20000) THEN RAISE EXCEPTION 'Invalid recognition'; END IF;
        IF p_error IS NULL AND (p_result IS NULL OR length(btrim(COALESCE(p_result->>'text','')))=0) THEN
          p_error:='NO_RECOGNIZABLE_TEXT'; END IF;
        INSERT INTO app.image_recognition_results(workspace_id,item_id,attempt,text_content,warnings,usage,error_code,model_identifier)
          SELECT i.workspace_id,i.id,i.attempt,CASE WHEN p_error IS NULL THEN p_result->>'text' END,
            COALESCE(p_result->'warnings','[]'),COALESCE(p_usage,'{}'),left(p_error,80),model
          FROM app.model_configs WHERE id=j.vision_config_id;
        UPDATE app.image_import_items SET status=CASE WHEN p_error IS NULL THEN 'succeeded' ELSE 'failed' END,
          error_code=left(p_error,80),lease_token=NULL,lease_until=NULL WHERE id=i.id;
        IF p_error IS NOT NULL THEN
          UPDATE app.image_imports SET status='failed',error_code=left(p_error,80) WHERE id=j.id; RETURN true;
        END IF;
        IF EXISTS(SELECT 1 FROM app.image_import_items WHERE import_id=j.id AND status<>'succeeded') THEN RETURN true; END IF;
        SELECT string_agg(r.text_content,E'\\n\\n' ORDER BY it.ordinal) INTO body
          FROM app.image_import_items it JOIN app.image_recognition_results r ON r.item_id=it.id AND r.attempt=it.attempt
          WHERE it.import_id=j.id;
        IF length(j.supplemental_text)>0 THEN body:=body||E'\\n\\n'||j.supplemental_text; END IF;
        SELECT COALESCE(jsonb_agg(w.value),'[]') INTO warn FROM app.image_import_items it
          JOIN app.image_recognition_results r ON r.item_id=it.id AND r.attempt=it.attempt
          CROSS JOIN LATERAL jsonb_array_elements(r.warnings) w WHERE it.import_id=j.id;
        IF length(body)>20000 THEN
          UPDATE app.image_imports SET status='needs_review',warnings=warn,error_code='TRANSCRIPT_TOO_LONG' WHERE id=j.id;
          RETURN true;
        END IF;
        PERFORM id FROM app.workspaces WHERE id=j.workspace_id FOR UPDATE;
        SELECT d.id INTO duplicate_id FROM app.documents d JOIN app.document_versions v ON v.id=d.current_version_id
          WHERE d.workspace_id=j.workspace_id AND d.owner_user_id=j.owner_user_id AND d.deleted_at IS NULL
            AND d.document_kind='interview_experience' AND v.raw_text=body LIMIT 1;
        IF duplicate_id IS NOT NULL THEN
          UPDATE app.image_imports SET status='needs_review',duplicate_document_id=duplicate_id,
            warnings=warn,error_code='SOURCE_DUPLICATE' WHERE id=j.id; RETURN true;
        END IF;
        INSERT INTO app.documents(workspace_id,owner_user_id,title,document_kind,source_type,license_state,authorization_ack_at,is_demo)
          VALUES(j.workspace_id,j.owner_user_id,j.title,'interview_experience','upload','user_confirmed',j.consent_at,j.is_demo)
          RETURNING id INTO did;
        INSERT INTO app.document_versions(workspace_id,document_id,version_no,created_by,content_hash,title_snapshot,raw_text,language)
          VALUES(j.workspace_id,did,1,j.owner_user_id,encode(sha256(convert_to(body,'UTF8')),'hex'),j.title,body,'zh-CN')
          RETURNING id INTO vid;
        UPDATE app.documents SET current_version_id=vid WHERE id=did;
        INSERT INTO app.document_asset_links(workspace_id,document_version_id,asset_id,ordinal,role)
          SELECT workspace_id,vid,asset_id,ordinal,'source_image' FROM app.image_import_items WHERE import_id=j.id;
        INSERT INTO app.document_segments(workspace_id,document_version_id,asset_id,parser_version,parse_revision,
          segment_no,text_content,char_start,char_end,page_no)
          SELECT workspace_id,vid,asset_id,'image-transcription-v1',1,ordinal,text_content,start_pos,
            start_pos+length(text_content),ordinal+1 FROM (
            SELECT it.workspace_id,it.asset_id,it.ordinal,r.text_content,
              COALESCE(sum(length(r.text_content)+2) OVER(ORDER BY it.ordinal
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING),0)::integer AS start_pos
            FROM app.image_import_items it JOIN app.image_recognition_results r ON r.item_id=it.id AND r.attempt=it.attempt
            WHERE it.import_id=j.id) parts;
        SELECT * INTO c FROM app.model_configs WHERE id=j.chat_config_id;
        INSERT INTO app.extraction_jobs(workspace_id,owner_user_id,document_id,document_version_id,model_config_id,
          config_version,provider,model,client_request_id,payload_hash,prompt_version,consent_at)
          VALUES(j.workspace_id,j.owner_user_id,did,vid,c.id,c.row_version,c.provider,c.model,
            gen_random_uuid(),j.payload_hash,'interview-extraction-v1',j.consent_at) RETURNING id INTO eid;
        UPDATE app.image_imports SET status='extracting',document_id=did,extraction_job_id=eid,warnings=warn WHERE id=j.id;
        UPDATE app.workspaces SET content_revision=content_revision+1 WHERE id=j.workspace_id;
        RETURN true;
      END $$""")
    # Extend already shipped functions without editing historical revisions.
    for signature, old, new in (
        ("claim_extraction()", "'base_url',c.base_url", "'json_mode',c.json_mode,'base_url',c.base_url"),
        ("claim_answer()", "'base_url',c.base_url", "'json_mode',c.json_mode,'base_url',c.base_url"),
        ("extraction_eligible(uuid)", "AND c.row_version=j.config_version", "AND c.row_version=j.config_version AND c.purpose='chat'"),
    ):
        definition = op.get_bind().execute(text("SELECT pg_get_functiondef(CAST(:s AS regprocedure))"),
                                          {"s": "app." + signature}).scalar_one()
        if definition.count(old) != 1:
            raise RuntimeError(f"Unexpected definition {signature}")
        op.execute(definition.replace(old, new))
    automatic_publication()
    function("publish_next_image_extraction()", """CREATE FUNCTION app.publish_next_image_extraction() RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE candidate uuid; done boolean; BEGIN
        SELECT j.id INTO candidate FROM app.image_imports j JOIN app.extraction_jobs e ON e.id=j.extraction_job_id
          WHERE j.status='extracting' AND j.deleted_at IS NULL AND e.status='awaiting_review'
          ORDER BY j.created_at,j.id LIMIT 1;
        IF candidate IS NULL THEN RETURN false; END IF;
        PERFORM w.id FROM app.workspaces w JOIN app.image_imports j ON j.workspace_id=w.id
          WHERE j.id=candidate FOR UPDATE OF w SKIP LOCKED;
        IF NOT FOUND THEN RETURN false; END IF;
        PERFORM id FROM app.image_imports WHERE id=candidate AND status='extracting' FOR UPDATE;
        IF NOT FOUND THEN RETURN false; END IF;
        SELECT app.publish_image_extraction(extraction_job_id) INTO done FROM app.image_imports WHERE id=candidate;
        IF NOT done THEN UPDATE app.image_imports SET status='needs_review' WHERE id=candidate; END IF;
        IF done THEN UPDATE app.image_imports SET status='needs_review',error_code=NULL WHERE id=candidate; END IF;
        RETURN true;
      END $$""")
    function("retry_image_publication(uuid,bigint)", """CREATE FUNCTION app.retry_image_publication(p_id uuid,p_version bigint)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE j app.image_imports; done boolean; BEGIN
        PERFORM id FROM app.workspaces WHERE id=app.request_workspace_id() FOR UPDATE;
        SELECT * INTO j FROM app.image_imports WHERE id=p_id AND workspace_id=app.request_workspace_id()
          AND owner_user_id=app.request_user_id() AND deleted_at IS NULL FOR UPDATE;
        IF j.id IS NULL OR j.row_version<>p_version OR j.error_code IS DISTINCT FROM 'AUTO_PUBLICATION_FAILED'
          OR j.status<>'needs_review' THEN RETURN false; END IF;
        UPDATE app.image_imports SET status='extracting' WHERE id=j.id;
        done:=app.publish_image_extraction(j.extraction_job_id);
        UPDATE app.image_imports SET status='needs_review',error_code=CASE WHEN done THEN NULL ELSE error_code END WHERE id=j.id;
        RETURN done;
      END $$""", "interviewflow_app")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")


def automatic_publication():
    tables = ("target_profiles target_profile_versions real_interview_cases real_interview_case_versions "
              "real_interview_rounds real_interview_round_versions round_source_links document_segments "
              "question_occurrences questions question_versions occurrence_question_links library_terms occurrence_classifications").split()
    for table in tables:
        op.execute(f"GRANT SELECT,INSERT ON app.{table} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY image_publish_executor ON app.{table} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
    for table in ("target_profiles", "real_interview_cases", "real_interview_rounds", "questions"):
        op.execute(f"GRANT UPDATE(current_version_id) ON app.{table} TO interviewflow_auth_executor")
    function("publish_image_extraction(uuid)", """CREATE FUNCTION app.publish_image_extraction(p_id uuid) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE j app.extraction_jobs; imp app.image_imports; body text; demo boolean; result jsonb;
        ca jsonb; ro jsonb; qu jsonb; field jsonb; ev text; seen text[]:='{}'; n integer:=0; revision integer;
        profile uuid; pv uuid; cid uuid; cv uuid; rid uuid; rv uuid; link uuid; seg uuid; occ uuid; qid uuid; qv uuid;
        co uuid; role_id uuid; hash text; pos integer; BEGIN
        PERFORM w.id FROM app.workspaces w JOIN app.image_imports i ON i.workspace_id=w.id
          WHERE i.extraction_job_id=p_id FOR UPDATE OF w;
        SELECT * INTO imp FROM app.image_imports WHERE extraction_job_id=p_id FOR UPDATE;
        IF imp.id IS NULL OR imp.mode<>'automatic' OR imp.status<>'extracting' OR imp.deleted_at IS NOT NULL
          OR jsonb_array_length(imp.warnings)>0 OR imp.duplicate_document_id IS NOT NULL
          OR NOT app.image_import_eligible(imp.id) THEN RETURN false; END IF;
        PERFORM id FROM app.workspaces WHERE id=imp.workspace_id FOR UPDATE;
        SELECT * INTO j FROM app.extraction_jobs WHERE id=p_id FOR UPDATE;
        IF j.status<>'awaiting_review' OR NOT app.extraction_eligible(j.id) THEN RETURN false; END IF;
        SELECT v.raw_text,d.is_demo INTO body,demo FROM app.document_versions v
          JOIN app.documents d ON d.id=v.document_id WHERE v.id=j.document_version_id FOR UPDATE OF d;
        result:=j.model_result;
        IF result->>'is_interview'<>'true' OR jsonb_array_length(result->'cases')<>1 THEN RETURN false; END IF;
        -- Conservative publication rules. Unknown fields are allowed; ambiguity requires a person.
        FOR ca IN SELECT value FROM jsonb_array_elements(result->'cases') LOOP
          FOREACH ev IN ARRAY ARRAY['company','role','employment','recruitment','candidate_experience','required_experience','salary'] LOOP
            field:=ca->ev;
            IF field IS NULL THEN RETURN false; END IF;
            IF field->>'value' IS NOT NULL AND (
              length(COALESCE(field->>'evidence',''))=0 OR strpos(body,field->>'evidence')=0 OR
              (ev NOT IN ('employment') AND strpos(field->>'evidence',field->>'value')=0)) THEN RETURN false; END IF;
          END LOOP;
          FOR ro IN SELECT value FROM jsonb_array_elements(ca->'rounds') LOOP
            FOREACH ev IN ARRAY ARRAY['label','interview_date'] LOOP
              field:=ro->ev;
              IF field IS NULL OR (field->>'value' IS NOT NULL AND (
                length(COALESCE(field->>'evidence',''))=0 OR strpos(body,field->>'evidence')=0
                OR strpos(field->>'evidence',field->>'value')=0)) THEN RETURN false; END IF;
            END LOOP;
            FOR qu IN SELECT value FROM jsonb_array_elements(ro->'questions') LOOP
              ev:=qu->>'evidence'; n:=n+1;
              IF n>100 OR length(COALESCE(ev,''))=0 OR strpos(body,ev)=0
                OR strpos(substring(body FROM strpos(body,ev)+1),ev)>0 OR ev=ANY(seen)
                OR length(COALESCE(qu->>'text',''))=0 OR strpos(ev,qu->>'text')=0
                OR qu->>'origin'<>'directly_asked'
                OR qu->>'kind' NOT IN ('concept','scenario','coding','system_design','behavioral') THEN RETURN false; END IF;
              seen:=array_append(seen,ev);
            END LOOP;
          END LOOP;
        END LOOP;
        IF n=0 THEN RETURN false; END IF;
        IF EXISTS(SELECT 1 FROM app.extraction_jobs other JOIN app.document_versions v ON v.id=other.document_version_id
          WHERE other.workspace_id=j.workspace_id AND other.owner_user_id=j.owner_user_id AND other.status='approved'
          AND other.id<>j.id AND v.raw_text=body) THEN RETURN false; END IF;
        SELECT COALESCE(max(parse_revision),0)+1 INTO revision FROM app.document_segments WHERE document_version_id=j.document_version_id;
        n:=0;
        BEGIN
          FOR ca IN SELECT value FROM jsonb_array_elements(result->'cases') LOOP
            INSERT INTO app.target_profiles(workspace_id,extraction_job_id,owner_user_id,profile_kind)
              VALUES(j.workspace_id,j.id,j.owner_user_id,'reported_job') RETURNING id INTO profile;
            hash:=encode(sha256(convert_to(ca::text,'UTF8')),'hex');
            INSERT INTO app.target_profile_versions(workspace_id,extraction_job_id,profile_id,version_no,content_hash,
              company_raw,role_raw,employment_kind,origin_kind,extensions)
              VALUES(j.workspace_id,j.id,profile,1,hash,ca->'company'->>'value',ca->'role'->>'value',
                COALESCE(ca->'employment'->>'value','unknown'),'extraction_auto',
                jsonb_build_object('schema_version',1,'evidence_fields',ca-'rounds')) RETURNING id INTO pv;
            UPDATE app.target_profiles SET current_version_id=pv WHERE id=profile;
            INSERT INTO app.real_interview_cases(workspace_id,extraction_job_id,status,is_demo)
              VALUES(j.workspace_id,j.id,'approved',demo) RETURNING id INTO cid;
            INSERT INTO app.real_interview_case_versions(workspace_id,extraction_job_id,case_id,version_no,content_hash,target_profile_version_id)
              VALUES(j.workspace_id,j.id,cid,1,hash,pv) RETURNING id INTO cv;
            UPDATE app.real_interview_cases SET current_version_id=cv WHERE id=cid;
            co:=NULL; role_id:=NULL;
            IF length(btrim(COALESCE(ca->'company'->>'value','')))>0 THEN
              INSERT INTO app.library_terms(workspace_id,kind,name,normalized_name)
                VALUES(j.workspace_id,'company',btrim(ca->'company'->>'value'),btrim(ca->'company'->>'value')) ON CONFLICT DO NOTHING;
              SELECT id INTO co FROM app.library_terms WHERE workspace_id=j.workspace_id AND kind='company'
                AND normalized_name=btrim(ca->'company'->>'value');
            END IF;
            IF length(btrim(COALESCE(ca->'role'->>'value','')))>0 THEN
              INSERT INTO app.library_terms(workspace_id,kind,name,normalized_name)
                VALUES(j.workspace_id,'role',btrim(ca->'role'->>'value'),btrim(ca->'role'->>'value')) ON CONFLICT DO NOTHING;
              SELECT id INTO role_id FROM app.library_terms WHERE workspace_id=j.workspace_id AND kind='role'
                AND normalized_name=btrim(ca->'role'->>'value');
            END IF;
            FOR ro IN SELECT value FROM jsonb_array_elements(ca->'rounds') LOOP
              INSERT INTO app.real_interview_rounds(workspace_id,extraction_job_id,case_id,status,round_resolution_state)
                VALUES(j.workspace_id,j.id,cid,'approved',CASE WHEN ro->'label'->>'value' IS NULL THEN 'unspecified' ELSE 'identified' END)
                RETURNING id INTO rid;
              INSERT INTO app.real_interview_round_versions(workspace_id,extraction_job_id,round_id,version_no,content_hash,round_label_raw,notes)
                VALUES(j.workspace_id,j.id,rid,1,hash,ro->'label'->>'value',jsonb_build_object('interview_date',ro->'interview_date')::text)
                RETURNING id INTO rv;
              UPDATE app.real_interview_rounds SET current_version_id=rv WHERE id=rid;
              INSERT INTO app.round_source_links(workspace_id,extraction_job_id,round_id,document_version_id,relation_kind,review_state)
                VALUES(j.workspace_id,j.id,rid,j.document_version_id,'uncertain','approved') RETURNING id INTO link;
              FOR qu IN SELECT value FROM jsonb_array_elements(ro->'questions') LOOP
                ev:=qu->>'evidence'; pos:=strpos(body,ev)-1;
                INSERT INTO app.document_segments(workspace_id,extraction_job_id,document_version_id,parser_version,
                  parse_revision,segment_no,text_content,char_start,char_end,asset_id,page_no)
                  VALUES(j.workspace_id,j.id,j.document_version_id,'automatic-extraction-v1',revision,n,ev,pos,pos+length(ev),
                    (SELECT s.asset_id FROM app.document_segments s WHERE s.document_version_id=j.document_version_id
                      AND s.parser_version='image-transcription-v1' AND s.char_start<=pos AND s.char_end>=pos+length(ev) LIMIT 1),
                    (SELECT s.page_no FROM app.document_segments s WHERE s.document_version_id=j.document_version_id
                      AND s.parser_version='image-transcription-v1' AND s.char_start<=pos AND s.char_end>=pos+length(ev) LIMIT 1))
                  RETURNING id INTO seg;
                n:=n+1;
                INSERT INTO app.question_occurrences(workspace_id,extraction_job_id,round_id,source_link_id,document_version_id,
                  segment_id,sub_index,raw_question,question_origin,review_state)
                  VALUES(j.workspace_id,j.id,rid,link,j.document_version_id,seg,0,qu->>'text',qu->>'origin','approved') RETURNING id INTO occ;
                INSERT INTO app.questions(workspace_id,extraction_job_id,display_code,owner_user_id,status)
                  VALUES(j.workspace_id,j.id,'Q-'||replace(gen_random_uuid()::text,'-',''),j.owner_user_id,'approved') RETURNING id INTO qid;
                INSERT INTO app.question_versions(workspace_id,extraction_job_id,question_id,version_no,content_hash,title,question_kind,review_state)
                  VALUES(j.workspace_id,j.id,qid,1,encode(sha256(convert_to(qu::text,'UTF8')),'hex'),qu->>'text',qu->>'kind','approved')
                  RETURNING id INTO qv;
                UPDATE app.questions SET current_version_id=qv WHERE id=qid;
                INSERT INTO app.occurrence_question_links(workspace_id,extraction_job_id,occurrence_id,question_workspace_id,
                  question_id,question_version_id,decision_method,status)
                  VALUES(j.workspace_id,j.id,occ,j.workspace_id,qid,qv,'model','accepted');
                INSERT INTO app.occurrence_classifications(workspace_id,occurrence_id,version_no,company_id,role_id,employment,recruitment,reason)
                  VALUES(j.workspace_id,occ,1,co,role_id,COALESCE(ca->'employment'->>'value','unknown'),
                    CASE ca->'recruitment'->>'value' WHEN '校招' THEN 'campus' WHEN '社招' THEN 'social' ELSE 'unknown' END,
                    'AI自动整理；未经人工核对；未执行别名推断');
              END LOOP;
            END LOOP;
          END LOOP;
          UPDATE app.extraction_jobs SET status='approved',approved_result=result,review_origin='automatic',automatic_at=now() WHERE id=j.id;
          UPDATE app.workspaces SET content_revision=content_revision+1 WHERE id=j.workspace_id;
        EXCEPTION WHEN OTHERS THEN
          -- Savepoint rolls back only publication, retaining the paid extraction for manual recovery.
          UPDATE app.image_imports SET error_code='AUTO_PUBLICATION_FAILED' WHERE id=imp.id;
          RETURN false;
        END;
        RETURN true;
      END $$""", None)


def downgrade():
    raise RuntimeError("Use a reviewed forward migration; destructive downgrade disabled.")
