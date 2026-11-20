CREATE TABLE app.personalization_settings (
 owner_user_id uuid PRIMARY KEY REFERENCES app.app_users(id), workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
 use_profile boolean NOT NULL DEFAULT true, use_memory boolean NOT NULL DEFAULT true,
 auto_record boolean NOT NULL DEFAULT true, revision bigint NOT NULL DEFAULT 1,
 revocation_epoch bigint NOT NULL DEFAULT 1, forget_generation bigint NOT NULL DEFAULT 1,
 auto_since timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,owner_user_id));
CREATE TABLE app.memory_items (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL, owner_user_id uuid NOT NULL,
 kind text NOT NULL CHECK(kind IN ('fact','preference','goal','observation')),
 topic text NOT NULL CHECK(length(topic) BETWEEN 1 AND 120),
 content text NOT NULL CHECK(length(content)<=1800),
 state text NOT NULL DEFAULT 'active' CHECK(state IN ('active','inactive','needs_review','superseded','forgotten')),
 pinned boolean NOT NULL DEFAULT false, locked boolean NOT NULL DEFAULT false,
 origin text NOT NULL CHECK(origin IN ('manual','automatic')), progress text NOT NULL DEFAULT '',
 row_version bigint NOT NULL DEFAULT 1, manual_revision bigint NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id),
 CHECK(state='forgotten' OR length(btrim(content))>0));
CREATE INDEX memory_owner_page ON app.memory_items(owner_user_id,updated_at DESC,id DESC) WHERE state<>'forgotten';
CREATE INDEX memory_topic ON app.memory_items(owner_user_id,topic) WHERE state IN ('active','needs_review');
CREATE TABLE app.memory_sources (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, owner_user_id uuid NOT NULL,
 source_kind text NOT NULL CHECK(source_kind IN ('study','mock','training')),
 parent_id uuid NOT NULL, body text NOT NULL CHECK(length(body)<=8000), title text NOT NULL CHECK(length(title)<=300),
 source_version text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id));
CREATE TABLE app.memory_evidence (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,item_id uuid NOT NULL,source_id uuid NOT NULL,
 quote text NOT NULL CHECK(length(quote) BETWEEN 1 AND 1200),start_cp integer NOT NULL CHECK(start_cp>=0),
 end_cp integer NOT NULL CHECK(end_cp>start_cp), created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(item_id,source_id,start_cp,end_cp),
 FOREIGN KEY(workspace_id,owner_user_id,item_id) REFERENCES app.memory_items(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,source_id) REFERENCES app.memory_sources(workspace_id,owner_user_id,id));
CREATE TABLE app.memory_changes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,item_id uuid,
 action text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id));
CREATE TABLE app.memory_suppressions (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,topic text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(owner_user_id,topic),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id));
CREATE TABLE app.personalization_bundles (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,
 purpose text NOT NULL,profile_version bigint NOT NULL DEFAULT 0,revocation_epoch bigint NOT NULL,
 context jsonb NOT NULL CHECK(octet_length(context::text)<=50000),revoked boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id));
CREATE TABLE app.personalization_components (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,bundle_id uuid NOT NULL,item_id uuid NOT NULL,item_version bigint NOT NULL,
 PRIMARY KEY(bundle_id,item_id),
 FOREIGN KEY(workspace_id,owner_user_id,bundle_id) REFERENCES app.personalization_bundles(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,item_id) REFERENCES app.memory_items(workspace_id,owner_user_id,id));
CREATE INDEX personalization_item ON app.personalization_components(item_id,bundle_id);
CREATE TABLE app.coaching_jobs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,
 kind text NOT NULL CHECK(kind IN ('memory','mock_prepare','mock_turn','mock_review','mock_summary','mock_explain')),
 resource_id uuid,request_key uuid NOT NULL,payload_hash text NOT NULL,
 payload jsonb NOT NULL CHECK(octet_length(payload::text)<=180000), bundle_id uuid,
 model_config_id uuid NOT NULL,execution_hash text NOT NULL,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','saved','succeeded','failed','outcome_unknown','cancelled','invalidated')),
 lease uuid,lease_until timestamptz,started_at timestamptz,result jsonb,usage jsonb NOT NULL DEFAULT '{}',error_code text,
 not_before timestamptz NOT NULL DEFAULT clock_timestamp(),created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 finished_at timestamptz,attempt integer NOT NULL DEFAULT 1 CHECK(attempt BETWEEN 1 AND 3),
 forget_generation bigint NOT NULL DEFAULT 1,revocation_epoch bigint NOT NULL DEFAULT 1,
 UNIQUE(owner_user_id,request_key),UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id),
 FOREIGN KEY(workspace_id,owner_user_id,bundle_id) REFERENCES app.personalization_bundles(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
 CHECK(result IS NULL OR octet_length(result::text)<=160000));
CREATE INDEX coaching_claim ON app.coaching_jobs(kind,not_before,created_at) WHERE status IN ('queued','saved');
CREATE INDEX coaching_resource ON app.coaching_jobs(owner_user_id,resource_id,created_at);
CREATE TABLE app.memory_cursors (
 owner_user_id uuid NOT NULL,workspace_id uuid NOT NULL,source_id uuid NOT NULL,generation bigint NOT NULL,job_id uuid NOT NULL,
 PRIMARY KEY(owner_user_id,source_id,generation),
 FOREIGN KEY(workspace_id,owner_user_id,source_id) REFERENCES app.memory_sources(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id));

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['personalization_settings','memory_items','memory_sources','memory_evidence','memory_changes',
 'memory_suppressions','personalization_bundles','personalization_components','coaching_jobs','memory_cursors'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON app.%I TO interviewflow_auth_executor',t);
  EXECUTE format('CREATE POLICY executor ON app.%I TO interviewflow_auth_executor USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY owner ON app.%I TO interviewflow_app USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()) WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())',t);
  EXECUTE format('GRANT SELECT ON app.%I TO interviewflow_app',t);
 END LOOP;
END $$;

CREATE FUNCTION app.personalization_init() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
BEGIN
 IF app.request_user_id() IS NULL THEN RAISE EXCEPTION 'AUTH_REQUIRED'; END IF;
 INSERT INTO app.personalization_settings(owner_user_id,workspace_id) VALUES(app.request_user_id(),app.request_workspace_id())
 ON CONFLICT(owner_user_id) DO NOTHING;
END $$;

CREATE FUNCTION app.model_execution_hash(p_id uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(provider,model,base_url,key_ciphertext,purpose,recognition_mode,json_mode,ocr_prompt)::text,'UTF8')),'hex')
 FROM app.model_configs WHERE id=p_id AND enabled AND deleted_at IS NULL $$;

CREATE FUNCTION app.memory_source_valid(p_id uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.memory_sources; BEGIN
 SELECT * INTO s FROM app.memory_sources WHERE id=p_id;
 IF s.id IS NULL THEN RETURN false; END IF;
 IF s.source_kind='study' THEN RETURN EXISTS(SELECT 1 FROM app.study_messages m JOIN app.study_threads t ON t.id=m.thread_id
  WHERE m.id=s.id AND m.role='user' AND t.owner_user_id=s.owner_user_id AND t.status<>'deleted' AND app.study_thread_valid(t.id,false));
 ELSIF s.source_kind='training' THEN RETURN EXISTS(SELECT 1 FROM app.interview_answer_versions v JOIN app.interview_sessions i ON i.id=v.session_id
  WHERE v.id=s.id AND i.owner_user_id=s.owner_user_id AND i.deleted_at IS NULL AND app.interview_item_valid((SELECT item_id FROM app.interview_answers WHERE id=v.answer_id)));
 ELSIF s.source_kind='mock' THEN RETURN EXISTS(SELECT 1 FROM app.mock_interview_messages m JOIN app.mock_interview_sessions i ON i.id=m.session_id
  WHERE m.id=s.id AND m.role='user' AND i.owner_user_id=s.owner_user_id AND i.deleted_at IS NULL);
 END IF; RETURN false; END $$;

CREATE FUNCTION app.personalization_valid(p_id uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT p_id IS NULL OR EXISTS(SELECT 1 FROM app.personalization_bundles b JOIN app.personalization_settings s USING(owner_user_id,workspace_id)
 WHERE b.id=p_id AND NOT b.revoked AND b.revocation_epoch=s.revocation_epoch AND NOT EXISTS(
 SELECT 1 FROM app.personalization_components c JOIN app.memory_items m ON m.id=c.item_id
 WHERE c.bundle_id=b.id AND (m.state<>'active' OR (m.origin='automatic' AND NOT EXISTS(
 SELECT 1 FROM app.memory_evidence e WHERE e.item_id=m.id AND app.memory_source_valid(e.source_id)))))) $$;

CREATE FUNCTION app.personalization_freeze(p_purpose text,p_context jsonb,p_versions jsonb) RETURNS uuid
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE b uuid; s app.personalization_settings; x jsonb; BEGIN
 PERFORM app.personalization_init(); SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=app.request_user_id() FOR UPDATE;
 INSERT INTO app.personalization_bundles(workspace_id,owner_user_id,purpose,profile_version,revocation_epoch,context)
 VALUES(s.workspace_id,s.owner_user_id,left(p_purpose,60),COALESCE((p_context->>'profile_version')::bigint,0),s.revocation_epoch,p_context) RETURNING id INTO b;
 FOR x IN SELECT value FROM jsonb_array_elements(p_versions) LOOP
  IF NOT EXISTS(SELECT 1 FROM app.memory_items WHERE id=(x->>'id')::uuid AND owner_user_id=s.owner_user_id AND state='active' AND row_version=(x->>'row_version')::bigint)
   THEN RAISE EXCEPTION 'PERSONALIZATION_CHANGED'; END IF;
  INSERT INTO app.personalization_components VALUES(s.workspace_id,s.owner_user_id,b,(x->>'id')::uuid,(x->>'row_version')::bigint);
 END LOOP; RETURN b;
END $$;

CREATE FUNCTION app.memory_write(p_op text,p_id uuid,p jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.personalization_settings; m app.memory_items; k text; BEGIN
 PERFORM app.personalization_init(); SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=app.request_user_id() FOR UPDATE;
 IF p_op='settings' THEN
  IF s.revision IS DISTINCT FROM (p->>'revision')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
  IF (s.use_memory AND NOT (p->>'use_memory')::boolean) OR (s.use_profile AND NOT (p->>'use_profile')::boolean) THEN
   UPDATE app.personalization_bundles SET context='{}',revoked=true WHERE owner_user_id=s.owner_user_id;
   s.revocation_epoch:=s.revocation_epoch+1;
  END IF;
  UPDATE app.personalization_settings SET use_memory=(p->>'use_memory')::boolean,use_profile=(p->>'use_profile')::boolean,
    auto_record=(p->>'auto_record')::boolean,auto_since=CASE WHEN NOT auto_record AND (p->>'auto_record')::boolean THEN clock_timestamp() ELSE auto_since END,
    revocation_epoch=s.revocation_epoch,revision=revision+1,updated_at=clock_timestamp() WHERE owner_user_id=s.owner_user_id RETURNING * INTO s;
  IF NOT s.auto_record THEN UPDATE app.coaching_jobs SET status='cancelled',payload='{}',result=NULL WHERE owner_user_id=s.owner_user_id AND kind='memory' AND status IN ('queued','running','saved'); END IF;
  RETURN to_jsonb(s);
 ELSIF p_op='clear' THEN
  INSERT INTO app.memory_suppressions SELECT workspace_id,owner_user_id,topic,clock_timestamp() FROM app.memory_items WHERE owner_user_id=s.owner_user_id AND state<>'forgotten' ON CONFLICT DO NOTHING;
  UPDATE app.memory_items SET state='forgotten',content='',row_version=row_version+1 WHERE owner_user_id=s.owner_user_id;
  DELETE FROM app.memory_evidence WHERE owner_user_id=s.owner_user_id;
  DELETE FROM app.memory_sources WHERE owner_user_id=s.owner_user_id AND NOT EXISTS(SELECT 1 FROM app.memory_cursors c WHERE c.source_id=memory_sources.id);
  UPDATE app.memory_sources SET body='' WHERE owner_user_id=s.owner_user_id;
  UPDATE app.personalization_settings SET forget_generation=forget_generation+1,revocation_epoch=revocation_epoch+1,auto_since=clock_timestamp(),revision=revision+1 WHERE owner_user_id=s.owner_user_id;
 ELSE
  IF p_op='add' THEN
   IF (SELECT count(*) FROM app.memory_items WHERE owner_user_id=s.owner_user_id AND state<>'forgotten')>=1000 THEN RAISE EXCEPTION 'MEMORY_LIMIT'; END IF;
   IF p_id IS NULL THEN p_id:=gen_random_uuid(); END IF;
   SELECT * INTO m FROM app.memory_items WHERE id=p_id;
   IF FOUND THEN IF m.owner_user_id<>s.owner_user_id THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF; RETURN to_jsonb(m); END IF;
   DELETE FROM app.memory_suppressions WHERE owner_user_id=s.owner_user_id AND topic=lower(btrim(p->>'topic'));
   INSERT INTO app.memory_items(id,workspace_id,owner_user_id,kind,topic,content,state,pinned,locked,origin,manual_revision)
   VALUES(p_id,s.workspace_id,s.owner_user_id,p->>'kind',lower(btrim(p->>'topic')),p->>'content',p->>'state',(p->>'pinned')::boolean,(p->>'locked')::boolean,'manual',1) RETURNING * INTO m;
  ELSE
   SELECT * INTO m FROM app.memory_items WHERE id=p_id AND owner_user_id=s.owner_user_id AND state<>'forgotten' FOR UPDATE;
   IF m.id IS NULL THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
   IF m.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p_op='delete' THEN
    INSERT INTO app.memory_suppressions VALUES(s.workspace_id,s.owner_user_id,m.topic,clock_timestamp()) ON CONFLICT DO NOTHING;
    UPDATE app.memory_items SET state='forgotten',content='',row_version=row_version+1,manual_revision=manual_revision+1,updated_at=clock_timestamp() WHERE id=m.id RETURNING * INTO m;
    UPDATE app.memory_sources SET body='' WHERE id IN (SELECT source_id FROM app.memory_evidence WHERE item_id=m.id)
      AND NOT EXISTS(SELECT 1 FROM app.memory_evidence e WHERE e.source_id=memory_sources.id AND e.item_id<>m.id);
    DELETE FROM app.memory_evidence WHERE item_id=m.id;
   ELSIF p_op='edit' THEN
    UPDATE app.memory_items SET content=p->>'content',topic=lower(btrim(p->>'topic')),kind=p->>'kind',state=p->>'state',
     pinned=(p->>'pinned')::boolean,locked=(p->>'locked')::boolean,manual_revision=manual_revision+1,row_version=row_version+1,
     updated_at=clock_timestamp() WHERE id=m.id RETURNING * INTO m;
   ELSE RAISE EXCEPTION 'INVALID_INPUT'; END IF;
  END IF;
  INSERT INTO app.memory_changes(workspace_id,owner_user_id,item_id,action) VALUES(s.workspace_id,s.owner_user_id,m.id,p_op);
  UPDATE app.personalization_settings SET revision=revision+1 WHERE owner_user_id=s.owner_user_id;
 END IF;
 -- Revoke frozen copies and any still-pending extraction that predates a manual change.
 IF p_op<>'add' THEN
  UPDATE app.personalization_bundles SET context='{}',revoked=true WHERE owner_user_id=s.owner_user_id;
  UPDATE app.personalization_settings SET revocation_epoch=revocation_epoch+1 WHERE owner_user_id=s.owner_user_id;
  UPDATE app.coaching_jobs SET status=CASE WHEN status IN ('queued','running','saved') THEN 'invalidated' ELSE status END,
    payload='{}',result=NULL,error_code=CASE WHEN status IN ('queued','running','saved') THEN 'MEMORY_CHANGED' ELSE error_code END
    WHERE owner_user_id=s.owner_user_id AND kind='memory';
 END IF;
 RETURN COALESCE(to_jsonb(m),'{}');
END $$;

CREATE FUNCTION app.coaching_enqueue(p_kind text,p_resource uuid,p_payload jsonb,p_bundle uuid,p_model uuid,p_key uuid,p_hash text,p_delay integer DEFAULT 0)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.personalization_settings;j app.coaching_jobs;h text; BEGIN
 PERFORM app.personalization_init(); SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=app.request_user_id() FOR UPDATE;
 SELECT * INTO j FROM app.coaching_jobs WHERE owner_user_id=s.owner_user_id AND request_key=p_key;
 IF j.id IS NOT NULL THEN IF j.payload_hash<>p_hash THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT'; END IF; RETURN j.id; END IF;
 SELECT app.model_execution_hash(id) INTO h FROM app.model_configs WHERE id=p_model AND owner_user_id=s.owner_user_id AND purpose='chat' AND enabled AND deleted_at IS NULL;
 IF h IS NULL THEN RAISE EXCEPTION 'MODEL_CONFIG_CHANGED'; END IF;
 IF p_bundle IS NOT NULL AND NOT EXISTS(SELECT 1 FROM app.personalization_bundles WHERE id=p_bundle AND owner_user_id=s.owner_user_id AND app.personalization_valid(id)) THEN RAISE EXCEPTION 'PERSONALIZATION_CHANGED'; END IF;
 IF (SELECT count(*) FROM app.coaching_jobs WHERE owner_user_id=s.owner_user_id AND created_at>now()-interval '24 hours')>=180 THEN RAISE EXCEPTION 'BUDGET_EXCEEDED'; END IF;
 IF p_kind='memory' AND (NOT s.auto_record OR EXISTS(SELECT 1 FROM app.coaching_jobs WHERE owner_user_id=s.owner_user_id AND kind='memory' AND status IN ('queued','running','saved'))) THEN RETURN NULL; END IF;
 INSERT INTO app.coaching_jobs(workspace_id,owner_user_id,kind,resource_id,request_key,payload_hash,payload,bundle_id,model_config_id,execution_hash,forget_generation,revocation_epoch,not_before)
 VALUES(s.workspace_id,s.owner_user_id,p_kind,p_resource,p_key,p_hash,p_payload,p_bundle,p_model,h,s.forget_generation,s.revocation_epoch,clock_timestamp()+make_interval(secs=>LEAST(300,GREATEST(0,p_delay)))) RETURNING id INTO j.id;
 RETURN j.id; END $$;

CREATE FUNCTION app.coaching_valid(p_id uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.personalization_settings; x jsonb; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=j.owner_user_id;
 IF j.id IS NULL OR NOT EXISTS(SELECT 1 FROM app.app_users WHERE id=j.owner_user_id AND status='active')
 OR NOT EXISTS(SELECT 1 FROM app.workspace_memberships WHERE user_id=j.owner_user_id AND workspace_id=j.workspace_id AND status='active' AND role='owner')
 OR app.model_execution_hash(j.model_config_id) IS DISTINCT FROM j.execution_hash OR NOT app.personalization_valid(j.bundle_id) THEN RETURN false; END IF;
 IF j.kind='memory' THEN
  IF NOT s.auto_record OR j.forget_generation<>s.forget_generation OR j.revocation_epoch<>s.revocation_epoch THEN RETURN false; END IF;
  FOR x IN SELECT value FROM jsonb_array_elements(j.payload->'sources') LOOP IF NOT app.memory_source_valid((x->>'id')::uuid) THEN RETURN false; END IF; END LOOP;
 END IF; RETURN true; END $$;

CREATE FUNCTION app.coaching_claim(p_lane text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs; BEGIN
 UPDATE app.coaching_jobs SET status=CASE WHEN started_at IS NULL THEN 'queued' ELSE 'outcome_unknown' END,
 error_code=CASE WHEN started_at IS NOT NULL THEN 'MODEL_OUTCOME_UNKNOWN' END,lease=NULL,lease_until=NULL WHERE status='running' AND lease_until<clock_timestamp();
 SELECT * INTO j FROM app.coaching_jobs WHERE status IN ('queued','saved') AND not_before<=clock_timestamp() AND (lease_until IS NULL OR lease_until<clock_timestamp())
 AND CASE WHEN p_lane='live' THEN kind IN ('mock_prepare','mock_turn') ELSE kind NOT IN ('mock_prepare','mock_turn') END
 ORDER BY (status='saved') DESC,(kind<>'memory') DESC,created_at,id FOR UPDATE SKIP LOCKED LIMIT 1;
 IF j.id IS NULL THEN RETURN NULL; END IF;
 IF NOT app.coaching_valid(j.id) THEN UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED' WHERE id=j.id; RETURN jsonb_build_object('skipped',true); END IF;
 UPDATE app.coaching_jobs SET status=CASE WHEN status='saved' THEN 'saved' ELSE 'running' END,lease=gen_random_uuid(),lease_until=clock_timestamp()+interval '4 minutes' WHERE id=j.id RETURNING * INTO j;
 RETURN jsonb_build_object('id',j.id,'lease',j.lease,'kind',j.kind,'publish_only',j.status='saved'); END $$;

CREATE FUNCTION app.coaching_start(p_id uuid,p_lease uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.personalization_settings;cfg app.model_configs; BEGIN
 SELECT owner_user_id INTO j.owner_user_id FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=j.owner_user_id FOR UPDATE;
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id FOR UPDATE;
 IF j.status<>'running' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() OR j.started_at IS NOT NULL THEN RETURN NULL; END IF;
 IF NOT app.coaching_valid(j.id) THEN UPDATE app.coaching_jobs SET status='invalidated',payload='{}',error_code='INPUT_CHANGED' WHERE id=j.id; RETURN NULL; END IF;
 UPDATE app.coaching_jobs SET started_at=clock_timestamp() WHERE id=j.id;
 SELECT * INTO cfg FROM app.model_configs WHERE id=j.model_config_id;
 RETURN jsonb_build_object('id',j.id,'kind',j.kind,'resource_id',j.resource_id,'payload',j.payload,
  'personalization',COALESCE((SELECT context FROM app.personalization_bundles WHERE id=j.bundle_id),'{}'),
  'config',jsonb_build_object('provider',cfg.provider,'model',cfg.model,'base_url',cfg.base_url,'json_mode',cfg.json_mode,'key_ciphertext',cfg.key_ciphertext)); END $$;

CREATE FUNCTION app.coaching_finish(p_id uuid,p_lease uuid,p_result jsonb,p_usage jsonb,p_error text) RETURNS boolean
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ DECLARE j app.coaching_jobs; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id FOR UPDATE;
 IF j.status<>'running' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() OR j.started_at IS NULL THEN RETURN false; END IF;
 IF NOT app.coaching_valid(j.id) THEN UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED' WHERE id=j.id; RETURN false; END IF;
 UPDATE app.coaching_jobs SET result=p_result,usage=COALESCE(p_usage,'{}'),status=CASE WHEN p_error IS NULL AND p_result IS NOT NULL THEN 'saved' WHEN p_error='MODEL_OUTCOME_UNKNOWN' THEN 'outcome_unknown' ELSE 'failed' END,
 error_code=left(p_error,80),finished_at=clock_timestamp() WHERE id=j.id; RETURN true; END $$;

CREATE FUNCTION app.memory_publish(p_id uuid,p_lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.personalization_settings;x jsonb;src app.memory_sources;m app.memory_items; topic_key text; state_value text; BEGIN
 SELECT owner_user_id INTO j.owner_user_id FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=j.owner_user_id FOR UPDATE;
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id FOR UPDATE;
 IF j.kind<>'memory' OR j.status<>'saved' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() THEN RETURN false; END IF;
 IF NOT app.coaching_valid(j.id) THEN UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL WHERE id=j.id; RETURN false; END IF;
 IF jsonb_typeof(j.result->'items') IS DISTINCT FROM 'array' OR jsonb_array_length(j.result->'items')>12 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
 FOR x IN SELECT value FROM jsonb_array_elements(j.result->'items') LOOP
  SELECT * INTO src FROM app.memory_sources WHERE id=(x->>'source_id')::uuid AND owner_user_id=j.owner_user_id;
  IF src.id IS NULL OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(j.payload->'sources') y WHERE y->>'id'=src.id::text)
    OR (x->>'start')::integer<0 OR (x->>'end')::integer>(length(src.body)) OR (x->>'end')::integer<=(x->>'start')::integer
    OR substring(src.body FROM (x->>'start')::integer+1 FOR (x->>'end')::integer-(x->>'start')::integer) IS DISTINCT FROM x->>'quote' THEN RAISE EXCEPTION 'INVALID_EVIDENCE'; END IF;
  topic_key:=lower(btrim(x->>'topic'));
  IF EXISTS(SELECT 1 FROM app.memory_suppressions WHERE owner_user_id=j.owner_user_id AND topic=topic_key) THEN CONTINUE; END IF;
  SELECT * INTO m FROM app.memory_items WHERE owner_user_id=j.owner_user_id AND topic=topic_key AND state<>'forgotten' ORDER BY locked DESC,created_at LIMIT 1;
  IF m.id IS NOT NULL AND m.content=x->>'content' THEN NULL;
  ELSIF m.id IS NOT NULL AND m.kind='observation' AND x->>'kind'='observation' AND NOT m.locked AND m.manual_revision=0 THEN
   UPDATE app.memory_items SET content=x->>'content',progress=COALESCE(x->>'progress',''),row_version=row_version+1,updated_at=clock_timestamp() WHERE id=m.id RETURNING * INTO m;
  ELSE
   state_value:=CASE WHEN m.id IS NOT NULL OR x->>'kind'='fact' THEN 'needs_review' ELSE 'active' END;
   IF (SELECT count(*) FROM app.memory_items WHERE owner_user_id=j.owner_user_id AND state<>'forgotten')>=1000 THEN CONTINUE; END IF;
   INSERT INTO app.memory_items(workspace_id,owner_user_id,kind,topic,content,state,origin,progress)
   VALUES(j.workspace_id,j.owner_user_id,x->>'kind',topic_key,x->>'content',state_value,'automatic',COALESCE(x->>'progress','')) RETURNING * INTO m;
  END IF;
  INSERT INTO app.memory_evidence VALUES(j.workspace_id,j.owner_user_id,m.id,src.id,x->>'quote',(x->>'start')::integer,(x->>'end')::integer,now()) ON CONFLICT DO NOTHING;
  INSERT INTO app.memory_changes(workspace_id,owner_user_id,item_id,action) VALUES(j.workspace_id,j.owner_user_id,m.id,'auto_evidence');
 END LOOP;
 UPDATE app.personalization_settings SET revision=revision+1 WHERE owner_user_id=j.owner_user_id;
 UPDATE app.coaching_jobs SET status='succeeded',payload='{}',result=NULL WHERE id=j.id;
 PERFORM app.memory_queue(j.owner_user_id); RETURN true; END $$;

DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text AS sig,proname FROM pg_proc WHERE pronamespace='app'::regnamespace AND proname IN (
 'personalization_init','model_execution_hash','memory_source_valid','personalization_valid','personalization_freeze','memory_write',
 'coaching_enqueue','coaching_valid','coaching_claim','coaching_start','coaching_finish','memory_publish') LOOP
  EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor';
  EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC';
  IF f.proname IN ('personalization_init','personalization_freeze','personalization_valid','memory_write','coaching_enqueue','memory_source_valid') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_app'; END IF;
  IF f.proname IN ('coaching_claim','coaching_start','coaching_finish','memory_publish') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_worker'; END IF;
 END LOOP; END $$;

CREATE FUNCTION app.memory_queue(p_user uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.personalization_settings;cfg uuid;srcs jsonb;old jsonb;jid uuid; BEGIN
 SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=p_user FOR UPDATE;
 IF s.owner_user_id IS NULL OR NOT s.auto_record OR EXISTS(SELECT 1 FROM app.coaching_jobs WHERE owner_user_id=p_user AND kind='memory' AND status IN ('queued','running','saved'))
 OR (SELECT count(*) FROM app.coaching_jobs WHERE owner_user_id=p_user AND kind='memory' AND created_at>now()-interval '24 hours')>=20 THEN RETURN; END IF;
 SELECT id INTO cfg FROM app.model_configs WHERE owner_user_id=p_user AND purpose='chat' AND enabled AND deleted_at IS NULL ORDER BY is_default DESC,created_at,id LIMIT 1;
 IF cfg IS NULL THEN RETURN; END IF;
 SELECT jsonb_agg(to_jsonb(x)) INTO srcs FROM (SELECT id,body,title,source_kind,created_at FROM app.memory_sources a
 WHERE owner_user_id=p_user AND created_at>=s.auto_since AND body<>'' AND app.memory_source_valid(id)
 AND NOT EXISTS(SELECT 1 FROM app.memory_cursors c WHERE c.source_id=a.id AND c.generation=s.forget_generation)
 ORDER BY created_at,id LIMIT 6) x;
 IF srcs IS NULL THEN RETURN; END IF;
 SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]') INTO old FROM (SELECT kind,topic,content,state,locked FROM app.memory_items
 WHERE owner_user_id=p_user AND state<>'forgotten' ORDER BY locked DESC,updated_at DESC LIMIT 60) x;
 INSERT INTO app.coaching_jobs(workspace_id,owner_user_id,kind,request_key,payload_hash,payload,model_config_id,execution_hash,
 forget_generation,revocation_epoch,not_before) VALUES(s.workspace_id,p_user,'memory',gen_random_uuid(),'automatic',
 jsonb_build_object('sources',srcs,'existing',old),cfg,app.model_execution_hash(cfg),s.forget_generation,s.revocation_epoch,clock_timestamp()+interval '5 minutes') RETURNING id INTO jid;
 INSERT INTO app.memory_cursors SELECT p_user,s.workspace_id,(x->>'id')::uuid,s.forget_generation,jid FROM jsonb_array_elements(srcs) x ON CONFLICT DO NOTHING;
END $$;

CREATE FUNCTION app.memory_collect(p_kind text,p_parent uuid,p_user uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.personalization_settings; BEGIN
 SELECT * INTO s FROM app.personalization_settings WHERE owner_user_id=p_user;
 IF s.owner_user_id IS NULL OR NOT s.auto_record THEN RETURN; END IF;
 IF p_kind='study' THEN
  INSERT INTO app.memory_sources(id,workspace_id,owner_user_id,source_kind,parent_id,body,title,source_version)
  SELECT m.id,t.workspace_id,t.owner_user_id,'study',t.id,m.body,'学习助手对话',m.row_version::text FROM app.study_messages m
  JOIN app.study_threads t ON t.id=m.thread_id WHERE t.id=p_parent AND t.owner_user_id=p_user AND m.role='user'
  AND m.created_at>=s.auto_since ON CONFLICT DO NOTHING;
 ELSIF p_kind='training' THEN
  INSERT INTO app.memory_sources(id,workspace_id,owner_user_id,source_kind,parent_id,body,title,source_version)
  SELECT v.id,i.workspace_id,i.owner_user_id,'training',i.id,v.body,'题库训练回答',v.version_no::text FROM app.interview_answer_versions v
  JOIN app.interview_sessions i ON i.id=v.session_id WHERE i.id=p_parent AND i.owner_user_id=p_user AND v.created_at>=s.auto_since ON CONFLICT DO NOTHING;
 ELSIF p_kind='mock' THEN
  INSERT INTO app.memory_sources(id,workspace_id,owner_user_id,source_kind,parent_id,body,title,source_version)
  SELECT m.id,i.workspace_id,i.owner_user_id,'mock',i.id,m.body,'模拟面试 · '||left(i.role,100),'1' FROM app.mock_interview_messages m
  JOIN app.mock_interview_sessions i ON i.id=m.session_id WHERE i.id=p_parent AND i.owner_user_id=p_user AND m.role='user'
  AND m.created_at>=s.auto_since ON CONFLICT DO NOTHING;
 END IF;
 PERFORM app.memory_queue(p_user);
END $$;

CREATE FUNCTION app.memory_collect_trigger() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 IF TG_TABLE_NAME='study_messages' THEN
  IF NEW.role='assistant' THEN PERFORM app.memory_collect('study',NEW.thread_id,NEW.owner_user_id); END IF;
 ELSIF TG_TABLE_NAME='interview_sessions' THEN
  IF NEW.status='completed' AND OLD.status<>'completed' THEN PERFORM app.memory_collect('training',NEW.id,NEW.owner_user_id); END IF;
 END IF;
 RETURN NEW; END $$;
CREATE TRIGGER study_memory_collect AFTER INSERT ON app.study_messages FOR EACH ROW WHEN (NEW.role='assistant') EXECUTE FUNCTION app.memory_collect_trigger();
CREATE TRIGGER training_memory_collect AFTER UPDATE OF status ON app.interview_sessions FOR EACH ROW EXECUTE FUNCTION app.memory_collect_trigger();
DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text AS sig FROM pg_proc WHERE pronamespace='app'::regnamespace AND proname IN ('memory_queue','memory_collect','memory_collect_trigger') LOOP
 EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor'; EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC'; END LOOP; END $$;
