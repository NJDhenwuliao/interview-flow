CREATE TABLE app.link_imports(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
 owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
 platform text NOT NULL CHECK(platform IN ('nowcoder','xiaohongshu','douyin')),
 external_id text, canonical_url text NOT NULL, url_ciphertext text,
 client_request_id uuid NOT NULL,payload_hash text NOT NULL,
 mode text NOT NULL CHECK(mode IN ('automatic','review')),
 chat_config_id uuid NOT NULL,chat_config_version bigint NOT NULL,
 vision_config_id uuid,vision_config_version bigint,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','acquiring','waiting_login','failed','submitted','duplicate','cancelled')),
 interactive boolean NOT NULL DEFAULT false,clear_requested boolean NOT NULL DEFAULT false,
 title text, error_code text, image_count integer NOT NULL DEFAULT 0 CHECK(image_count BETWEEN 0 AND 10),
 document_id uuid,image_import_id uuid,extraction_job_id uuid,duplicate_job_id uuid,
 lease_token uuid,lease_until timestamptz,attempt integer NOT NULL DEFAULT 0,
 parser_version text,acquired_at timestamptz,consent_at timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 row_version bigint NOT NULL DEFAULT 1,
 UNIQUE(workspace_id,id),UNIQUE(workspace_id,owner_user_id,client_request_id),
 FOREIGN KEY(workspace_id,chat_config_id) REFERENCES app.model_configs(workspace_id,id),
 FOREIGN KEY(workspace_id,vision_config_id) REFERENCES app.model_configs(workspace_id,id),
 FOREIGN KEY(workspace_id,document_id) REFERENCES app.documents(workspace_id,id),
 FOREIGN KEY(workspace_id,image_import_id) REFERENCES app.image_imports(workspace_id,id),
 FOREIGN KEY(workspace_id,extraction_job_id) REFERENCES app.extraction_jobs(workspace_id,id),
 FOREIGN KEY(workspace_id,duplicate_job_id) REFERENCES app.link_imports(workspace_id,id)
);
CREATE INDEX link_queue ON app.link_imports(status,created_at);
CREATE INDEX link_identity ON app.link_imports(workspace_id,platform,external_id);
CREATE TRIGGER bump_version BEFORE UPDATE ON app.link_imports FOR EACH ROW EXECUTE FUNCTION app.bump_row_version();
ALTER TABLE app.link_imports ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.link_imports FORCE ROW LEVEL SECURITY;
CREATE POLICY owner ON app.link_imports TO interviewflow_app
 USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())
 WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id());
CREATE POLICY executor ON app.link_imports TO interviewflow_auth_executor USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON app.link_imports TO interviewflow_app;
GRANT UPDATE(status,error_code,interactive,clear_requested,lease_token,lease_until,vision_config_id,vision_config_version) ON app.link_imports TO interviewflow_app;
GRANT SELECT,INSERT,UPDATE ON app.link_imports TO interviewflow_auth_executor;

CREATE TABLE app.link_worker_health(id boolean PRIMARY KEY DEFAULT true CHECK(id),seen_at timestamptz NOT NULL);
ALTER TABLE app.link_worker_health ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.link_worker_health FORCE ROW LEVEL SECURITY;
CREATE POLICY executor ON app.link_worker_health TO interviewflow_auth_executor USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON app.link_worker_health TO interviewflow_auth_executor;

CREATE FUNCTION app.link_worker_online() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog,app AS $$
 SELECT app.request_user_id() IS NOT NULL AND EXISTS(SELECT 1 FROM app.link_worker_health WHERE seen_at>now()-interval '30 seconds') $$;

CREATE FUNCTION app.link_pulse(p_id uuid,p_lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
BEGIN
 INSERT INTO app.link_worker_health(id,seen_at) VALUES(true,now()) ON CONFLICT(id) DO UPDATE SET seen_at=excluded.seen_at;
 RETURN EXISTS(SELECT 1 FROM app.link_imports WHERE id=p_id AND lease_token=p_lease
 AND (status='acquiring' OR clear_requested) AND lease_until>now());
END $$;

CREATE FUNCTION app.link_claim() RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.link_imports; l uuid; BEGIN
 INSERT INTO app.link_worker_health(id,seen_at) VALUES(true,now()) ON CONFLICT(id) DO UPDATE SET seen_at=excluded.seen_at;
 -- Acquisition never calls a paid model. Expired fetches may safely resume.
 UPDATE app.link_imports SET status='queued',lease_token=NULL,lease_until=NULL,error_code='LINK_FETCH_INTERRUPTED',interactive=false
 WHERE status='acquiring' AND lease_until<now();
 SELECT * INTO j FROM app.link_imports x WHERE (status='queued' OR clear_requested)
 AND (lease_until IS NULL OR lease_until<now())
 AND EXISTS(SELECT 1 FROM app.workspace_memberships WHERE workspace_id=x.workspace_id AND user_id=x.owner_user_id AND status='active' AND role='owner')
 AND NOT EXISTS(SELECT 1 FROM app.link_imports y WHERE y.workspace_id=x.workspace_id AND y.owner_user_id=x.owner_user_id
 AND y.platform=x.platform AND y.lease_until>now())
 ORDER BY clear_requested DESC,created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
 IF NOT FOUND THEN RETURN NULL; END IF;
 l:=gen_random_uuid();
 UPDATE app.link_imports SET lease_token=l,lease_until=now()+interval '5 minutes',attempt=attempt+1,
 status=CASE WHEN clear_requested THEN status ELSE 'acquiring' END WHERE id=j.id;
 RETURN jsonb_build_object('id',j.id,'lease',l,'workspace_id',j.workspace_id,'owner_user_id',j.owner_user_id,
 'platform',j.platform,'url_ciphertext',j.url_ciphertext,'interactive',j.interactive,'clear',j.clear_requested);
END $$;

CREATE FUNCTION app.link_finish(p_id uuid,p_lease uuid,p_post jsonb,p_assets jsonb,p_error text)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.link_imports;c app.model_configs;v app.model_configs;a jsonb;aid uuid;i integer:=0;
 did uuid;vid uuid;eid uuid;imp uuid;other uuid;body text;BEGIN
 SELECT * INTO j FROM app.link_imports WHERE id=p_id FOR UPDATE;
 IF NOT FOUND OR j.lease_token IS DISTINCT FROM p_lease OR j.lease_until<now() THEN RETURN jsonb_build_object('accepted',false); END IF;
 IF j.clear_requested THEN
  UPDATE app.link_imports SET clear_requested=false,error_code=p_error,lease_token=NULL,lease_until=NULL WHERE id=j.id;
  RETURN jsonb_build_object('accepted',true,'keep_assets',false);
 END IF;
 IF j.status<>'acquiring' THEN RETURN jsonb_build_object('accepted',false); END IF;
 IF p_error IS NOT NULL THEN
  UPDATE app.link_imports SET status=CASE WHEN p_error='LINK_NEEDS_LOGIN' THEN 'waiting_login' ELSE 'failed' END,
   error_code=left(p_error,80),interactive=false,lease_token=NULL,lease_until=NULL WHERE id=j.id;
  RETURN jsonb_build_object('accepted',true,'keep_assets',false);
 END IF;
 IF jsonb_typeof(p_post)<>'object' OR jsonb_typeof(p_assets)<>'array'
 OR length(COALESCE(p_post->>'title','')) NOT BETWEEN 1 AND 120
 OR length(COALESCE(p_post->>'body',''))>20000 OR length(COALESCE(p_post->>'external_id','')) NOT BETWEEN 1 AND 100
 OR jsonb_array_length(p_assets)>10 OR (p_post->>'image_count')::integer<>jsonb_array_length(p_assets)
 THEN RAISE EXCEPTION 'Invalid acquired post'; END IF;
 PERFORM id FROM app.workspaces WHERE id=j.workspace_id FOR UPDATE;
 IF NOT EXISTS(SELECT 1 FROM app.workspace_memberships WHERE user_id=j.owner_user_id AND workspace_id=j.workspace_id AND role='owner' AND status='active')
 THEN p_error:='LINK_ACCESS_REVOKED'; END IF;
 SELECT * INTO c FROM app.model_configs WHERE id=j.chat_config_id AND workspace_id=j.workspace_id AND enabled AND deleted_at IS NULL AND row_version=j.chat_config_version;
 IF NOT FOUND THEN p_error:='SOURCE_OR_CONFIG_CHANGED'; END IF;
 IF jsonb_array_length(p_assets)>0 THEN
  SELECT * INTO v FROM app.model_configs WHERE id=j.vision_config_id AND workspace_id=j.workspace_id AND enabled AND deleted_at IS NULL AND row_version=j.vision_config_version;
  IF NOT FOUND THEN p_error:='LINK_VISION_REQUIRED'; END IF;
 END IF;
 IF p_error IS NOT NULL THEN
  UPDATE app.link_imports SET status='failed',error_code=p_error,lease_token=NULL,lease_until=NULL WHERE id=j.id;
  RETURN jsonb_build_object('accepted',true,'keep_assets',false);
 END IF;
 SELECT id INTO did FROM app.documents WHERE workspace_id=j.workspace_id AND owner_user_id=j.owner_user_id AND deleted_at IS NULL
 AND source_platform=j.platform AND external_id=p_post->>'external_id';
 SELECT id INTO other FROM app.link_imports WHERE workspace_id=j.workspace_id AND owner_user_id=j.owner_user_id AND id<>j.id
 AND platform=j.platform AND external_id=p_post->>'external_id' AND status='submitted' ORDER BY created_at,id LIMIT 1;
 IF did IS NOT NULL OR other IS NOT NULL THEN
  UPDATE app.link_imports SET status='duplicate',document_id=did,duplicate_job_id=other,url_ciphertext=NULL,
   external_id=p_post->>'external_id',canonical_url=p_post->>'canonical_url',lease_token=NULL,lease_until=NULL WHERE id=j.id;
  RETURN jsonb_build_object('accepted',true,'keep_assets',false);
 END IF;
 -- Reserve the identity before image OCR can materialize its document.
 UPDATE app.link_imports SET external_id=p_post->>'external_id',canonical_url=p_post->>'canonical_url',title=p_post->>'title',
 image_count=jsonb_array_length(p_assets),parser_version='link-v1',acquired_at=now() WHERE id=j.id;
 body:=p_post->>'body';
 IF jsonb_array_length(p_assets)>0 THEN
  IF length(body)>5000 THEN RAISE EXCEPTION 'Image supplemental text too long'; END IF;
  IF (SELECT COALESCE(sum((value->>'byte_size')::bigint),0) FROM jsonb_array_elements(p_assets))>52428800
  OR (SELECT COALESCE(sum(byte_size),0) FROM app.assets WHERE workspace_id=j.workspace_id AND deleted_at IS NULL)
    +(SELECT COALESCE(sum((value->>'byte_size')::bigint),0) FROM jsonb_array_elements(p_assets))>524288000
  THEN
   UPDATE app.link_imports SET status='failed',error_code='IMAGE_STORAGE_LIMIT',lease_token=NULL,lease_until=NULL WHERE id=j.id;
   RETURN jsonb_build_object('accepted',true,'keep_assets',false);
  END IF;
  INSERT INTO app.image_imports(workspace_id,owner_user_id,title,supplemental_text,mode,vision_config_id,vision_config_version,
   chat_config_id,chat_config_version,client_request_id,payload_hash,consent_at)
  VALUES(j.workspace_id,j.owner_user_id,p_post->>'title',body,j.mode,j.vision_config_id,j.vision_config_version,
   j.chat_config_id,j.chat_config_version,gen_random_uuid(),j.payload_hash,j.consent_at) RETURNING id INTO imp;
  FOR a IN SELECT value FROM jsonb_array_elements(p_assets) LOOP
   INSERT INTO app.assets(workspace_id,owner_user_id,storage_backend,object_key,display_key,mime_type,byte_size,sha256,width,height,scan_state,client_request_id)
   VALUES(j.workspace_id,j.owner_user_id,'local',a->>'object_key',a->>'display_key',a->>'mime_type',(a->>'byte_size')::bigint,
    a->>'sha256',(a->>'width')::integer,(a->>'height')::integer,'clean',gen_random_uuid()) RETURNING id INTO aid;
   INSERT INTO app.image_import_items(workspace_id,import_id,asset_id,ordinal) VALUES(j.workspace_id,imp,aid,i);i:=i+1;
  END LOOP;
 ELSE
  IF length(btrim(body))=0 THEN RAISE EXCEPTION 'Empty post'; END IF;
  -- Reuse an identical manual source without adding a duplicate model call.
  SELECT d.id INTO did FROM app.documents d JOIN app.document_versions dv ON dv.id=d.current_version_id
   WHERE d.workspace_id=j.workspace_id AND d.owner_user_id=j.owner_user_id AND d.deleted_at IS NULL
   AND d.document_kind='interview_experience' AND dv.raw_text=body LIMIT 1;
  IF did IS NOT NULL THEN
   UPDATE app.link_imports SET status='duplicate',document_id=did,url_ciphertext=NULL,lease_token=NULL,lease_until=NULL WHERE id=j.id;
   RETURN jsonb_build_object('accepted',true,'keep_assets',false);
  END IF;
  INSERT INTO app.documents(workspace_id,owner_user_id,title,document_kind,source_type,source_platform,external_id,canonical_url,license_state,authorization_ack_at)
  VALUES(j.workspace_id,j.owner_user_id,p_post->>'title','interview_experience','permitted_web',j.platform,p_post->>'external_id',p_post->>'canonical_url','user_confirmed',j.consent_at) RETURNING id INTO did;
  INSERT INTO app.document_versions(workspace_id,document_id,version_no,created_by,content_hash,title_snapshot,raw_text,language,fetched_at)
  VALUES(j.workspace_id,did,1,j.owner_user_id,encode(sha256(convert_to(body,'UTF8')),'hex'),p_post->>'title',body,'zh-CN',now()) RETURNING id INTO vid;
  UPDATE app.documents SET current_version_id=vid WHERE id=did;
  INSERT INTO app.extraction_jobs(workspace_id,owner_user_id,document_id,document_version_id,model_config_id,config_version,provider,model,client_request_id,payload_hash,prompt_version,consent_at)
  VALUES(j.workspace_id,j.owner_user_id,did,vid,c.id,c.row_version,c.provider,c.model,gen_random_uuid(),j.payload_hash,'interview-extraction-v1',j.consent_at) RETURNING id INTO eid;
  UPDATE app.workspaces SET content_revision=content_revision+1 WHERE id=j.workspace_id;
 END IF;
 UPDATE app.link_imports SET status='submitted',document_id=did,extraction_job_id=eid,image_import_id=imp,
  url_ciphertext=NULL,error_code=NULL,interactive=false,lease_token=NULL,lease_until=NULL WHERE id=j.id;
 RETURN jsonb_build_object('accepted',true,'keep_assets',true);
END $$;

-- Existing image OCR creates its document later. Attach source identity in the
-- same transaction; no model result, shared source or old version is rewritten.
GRANT UPDATE(source_type,source_platform,external_id,canonical_url) ON app.documents TO interviewflow_auth_executor;
CREATE FUNCTION app.link_image_source() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.link_imports; BEGIN
 IF NEW.document_id IS NOT NULL AND OLD.document_id IS DISTINCT FROM NEW.document_id THEN
  SELECT * INTO j FROM app.link_imports WHERE image_import_id=NEW.id AND workspace_id=NEW.workspace_id AND status='submitted';
  IF FOUND THEN
   UPDATE app.documents SET source_type='permitted_web',source_platform=j.platform,external_id=j.external_id,canonical_url=j.canonical_url
    WHERE id=NEW.document_id AND workspace_id=j.workspace_id AND owner_user_id=j.owner_user_id;
   UPDATE app.link_imports SET document_id=NEW.document_id,extraction_job_id=NEW.extraction_job_id WHERE id=j.id;
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER link_image_source AFTER UPDATE OF document_id ON app.image_imports FOR EACH ROW EXECUTE FUNCTION app.link_image_source();

DO $$ DECLARE s text; BEGIN
 FOREACH s IN ARRAY ARRAY['link_worker_online()','link_pulse(uuid,uuid)','link_claim()','link_finish(uuid,uuid,jsonb,jsonb,text)','link_image_source()'] LOOP
  EXECUTE 'ALTER FUNCTION app.'||s||' OWNER TO interviewflow_auth_executor';
  EXECUTE 'REVOKE ALL ON FUNCTION app.'||s||' FROM PUBLIC';
 END LOOP;
END $$;
GRANT EXECUTE ON FUNCTION app.link_worker_online() TO interviewflow_app;
GRANT EXECUTE ON FUNCTION app.link_claim(),app.link_pulse(uuid,uuid),app.link_finish(uuid,uuid,jsonb,jsonb,text) TO interviewflow_worker;
