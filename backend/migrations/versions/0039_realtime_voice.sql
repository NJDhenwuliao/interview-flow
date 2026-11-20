DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='interviewflow_voice') THEN
  CREATE ROLE interviewflow_voice LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
 ELSIF EXISTS(SELECT 1 FROM pg_roles r WHERE rolname='interviewflow_voice' AND
  (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication OR rolinherit
   OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid)
   OR EXISTS(SELECT 1 FROM pg_class WHERE relowner=r.oid))) THEN
  RAISE EXCEPTION 'Existing voice role is not restricted';
 END IF;
END $$;
GRANT USAGE ON SCHEMA app TO interviewflow_voice;
GRANT SELECT ON public.alembic_version TO interviewflow_voice;

ALTER TABLE app.mock_interview_sessions ADD COLUMN interaction_mode text NOT NULL DEFAULT 'text' CHECK(interaction_mode IN ('text','voice'));
CREATE TABLE app.speech_configs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,
 ws_url text NOT NULL,asr_model text NOT NULL,tts_model text NOT NULL,voice text NOT NULL,
 key_ciphertext text NOT NULL,key_hint text NOT NULL,chat_model_id uuid,enabled boolean NOT NULL DEFAULT true,
 row_version bigint NOT NULL DEFAULT 1,updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(owner_user_id),UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id),
 FOREIGN KEY(workspace_id,chat_model_id) REFERENCES app.model_configs(workspace_id,id));
CREATE TABLE app.voice_runtimes (
 id uuid PRIMARY KEY,capacity integer NOT NULL CHECK(capacity BETWEEN 1 AND 16),last_seen timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE app.voice_sessions (
 session_id uuid PRIMARY KEY,workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,config_id uuid NOT NULL,
 config_version bigint NOT NULL,model_hash text NOT NULL,bank jsonb NOT NULL DEFAULT '[]',
 room text,epoch bigint NOT NULL DEFAULT 0,claim_secret uuid,runtime_id uuid,lease uuid,lease_until timestamptz,
 state text NOT NULL DEFAULT 'ready' CHECK(state IN ('ready','connecting','active','paused','recovering','ended','text')),
 activity text NOT NULL DEFAULT 'listening',error_code text,connected_at timestamptz,active_since timestamptz,
 generation_id uuid,command_id uuid,command text,command_version bigint NOT NULL DEFAULT 0,
 request_key uuid,updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,owner_user_id,session_id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,config_id) REFERENCES app.speech_configs(workspace_id,owner_user_id,id));
CREATE TABLE app.voice_generations (
 id uuid PRIMARY KEY,workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,
 epoch bigint NOT NULL,question_id uuid NOT NULL,control jsonb,generated text NOT NULL DEFAULT '',
 delivered text NOT NULL DEFAULT '',delivery text NOT NULL DEFAULT 'none' CHECK(delivery IN ('none','partial','complete','unknown')),
 status text NOT NULL DEFAULT 'started',usage jsonb NOT NULL DEFAULT '{}',error_code text,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.voice_sessions(workspace_id,owner_user_id,session_id),
 UNIQUE(session_id,question_id),CHECK(length(generated)<=2500),CHECK(length(delivered)<=2500));
CREATE TABLE app.voice_transcripts (
 answer_id uuid PRIMARY KEY,workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,
 epoch bigint NOT NULL,body text NOT NULL CHECK(length(body) BETWEEN 1 AND 32000),revision bigint NOT NULL DEFAULT 1,
 message_ids uuid[] NOT NULL DEFAULT '{}',created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.voice_sessions(workspace_id,owner_user_id,session_id));
CREATE INDEX voice_generations_session ON app.voice_generations(session_id,created_at);

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['speech_configs','voice_sessions','voice_generations','voice_transcripts','voice_runtimes'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON app.%I TO interviewflow_auth_executor',t);
  EXECUTE format('CREATE POLICY executor ON app.%I TO interviewflow_auth_executor USING(true) WITH CHECK(true)',t);
  IF t<>'voice_runtimes' THEN
   EXECUTE format('CREATE POLICY owner ON app.%I TO interviewflow_app USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()) WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())',t);
  END IF;
 END LOOP;
END $$;
GRANT SELECT,INSERT,UPDATE ON app.speech_configs TO interviewflow_app;
GRANT INSERT(session_id,workspace_id,owner_user_id,config_id,config_version,model_hash,bank) ON app.voice_sessions TO interviewflow_app;
GRANT SELECT ON app.voice_generations,app.voice_transcripts TO interviewflow_app;

CREATE FUNCTION app.voice_heartbeat(p_runtime uuid,p_capacity integer) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 IF p_capacity NOT BETWEEN 1 AND 16 THEN RETURN false; END IF;
 INSERT INTO app.voice_runtimes(id,capacity,last_seen) VALUES(p_runtime,p_capacity,clock_timestamp())
 ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,capacity=excluded.capacity;
 RETURN true;
END $$;

CREATE FUNCTION app.voice_snapshot(p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE v app.voice_sessions; BEGIN
 SELECT * INTO v FROM app.voice_sessions WHERE session_id=p_id AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id();
 IF v.session_id IS NULL THEN RETURN NULL; END IF;
 IF v.state='ended' AND (v.lease_until<clock_timestamp() OR v.updated_at<clock_timestamp()-interval '10 seconds') THEN
  PERFORM app.mock_reports_enqueue(p_id);
 END IF;
 IF v.state IN ('connecting','active') AND (v.lease_until<clock_timestamp() OR v.lease_until IS NULL) THEN
  IF v.active_since IS NOT NULL THEN
   UPDATE app.mock_interview_sessions SET elapsed_seconds=elapsed_seconds+GREATEST(0,EXTRACT(epoch FROM LEAST(clock_timestamp(),v.lease_until)-v.active_since)::integer) WHERE id=p_id;
  END IF;
  UPDATE app.voice_sessions SET state='recovering',active_since=NULL,activity='idle',error_code='VOICE_DISCONNECTED',updated_at=clock_timestamp() WHERE session_id=p_id RETURNING * INTO v;
 END IF;
 RETURN jsonb_build_object('state',v.state,'activity',v.activity,'epoch',v.epoch,'error_code',v.error_code,
  'elapsed_seconds',(SELECT elapsed_seconds FROM app.mock_interview_sessions WHERE id=p_id)+CASE WHEN v.active_since IS NOT NULL AND v.state='active' THEN GREATEST(0,EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer) ELSE 0 END,
  'command_version',v.command_version,'runtime_ready',EXISTS(SELECT 1 FROM app.voice_runtimes WHERE last_seen>clock_timestamp()-interval '20 seconds'));
END $$;

CREATE FUNCTION app.voice_connect(p_id uuid,p_key uuid,p_takeover boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE v app.voice_sessions;s app.mock_interview_sessions;cfg app.speech_configs;rt uuid; BEGIN
 PERFORM pg_advisory_xact_lock(8743901);
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=p_id AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() AND deleted_at IS NULL FOR UPDATE;
 SELECT * INTO v FROM app.voice_sessions WHERE session_id=s.id FOR UPDATE;
 IF s.id IS NULL OR v.session_id IS NULL OR s.status IN ('ended','cancelled') OR s.interaction_mode<>'voice' THEN RAISE EXCEPTION 'VOICE_UNAVAILABLE'; END IF;
 SELECT * INTO cfg FROM app.speech_configs WHERE id=v.config_id AND enabled;
 IF cfg.id IS NULL OR NOT app.personalization_valid(s.bundle_id) OR NOT app.mock_sources_valid(s.id) THEN RAISE EXCEPTION 'VOICE_CONFIG_CHANGED'; END IF;
 IF v.request_key=p_key AND v.state='connecting' AND v.lease_until>clock_timestamp() THEN
  RETURN jsonb_build_object('room',v.room,'epoch',v.epoch,'claim_secret',v.claim_secret,'runtime_id',v.runtime_id);
 END IF;
 IF v.state IN ('connecting','active') AND v.lease_until>clock_timestamp() AND NOT p_takeover THEN RAISE EXCEPTION 'VOICE_ALREADY_CONNECTED'; END IF;
 SELECT r.id INTO rt FROM app.voice_runtimes r WHERE r.last_seen>clock_timestamp()-interval '20 seconds'
 AND (SELECT count(*) FROM app.voice_sessions x WHERE x.runtime_id=r.id AND x.session_id<>p_id AND x.state IN ('connecting','active') AND x.lease_until>clock_timestamp())<r.capacity
 ORDER BY r.last_seen DESC LIMIT 1;
 IF rt IS NULL THEN RAISE EXCEPTION 'VOICE_RUNTIME_UNAVAILABLE'; END IF;
 IF v.active_since IS NOT NULL THEN
  UPDATE app.mock_interview_sessions SET elapsed_seconds=elapsed_seconds+GREATEST(0,EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer) WHERE id=p_id;
 END IF;
 UPDATE app.voice_sessions SET epoch=epoch+1,room='if-voice-'||replace(p_id::text,'-','')||'-'||(epoch+1)::text,
  runtime_id=rt,claim_secret=gen_random_uuid(),lease=NULL,lease_until=clock_timestamp()+interval '60 seconds',active_since=NULL,
  config_version=cfg.row_version,model_hash=app.model_execution_hash(s.model_config_id),state='connecting',activity='connecting',error_code=NULL,
  request_key=p_key,command=NULL,command_id=NULL,updated_at=clock_timestamp() WHERE session_id=p_id RETURNING * INTO v;
 RETURN jsonb_build_object('room',v.room,'epoch',v.epoch,'claim_secret',v.claim_secret,'runtime_id',v.runtime_id);
END $$;

CREATE FUNCTION app.voice_command(p_id uuid,p_epoch bigint,p_command text,p_key uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE v app.voice_sessions;s app.mock_interview_sessions; BEGIN
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=p_id AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() AND deleted_at IS NULL FOR UPDATE;
 SELECT * INTO v FROM app.voice_sessions WHERE session_id=s.id FOR UPDATE;
 IF s.id IS NULL OR v.session_id IS NULL THEN RAISE EXCEPTION 'VOICE_UNAVAILABLE'; END IF;
 IF v.command_id=p_key THEN RETURN app.voice_snapshot(p_id); END IF;
 IF v.epoch<>p_epoch THEN RAISE EXCEPTION 'VOICE_STALE_CONNECTION'; END IF;
 IF s.status IN ('ended','cancelled') THEN RETURN app.voice_snapshot(p_id); END IF;
 IF p_command NOT IN ('pause','resume','finish','text','retry','replay') THEN RAISE EXCEPTION 'VOICE_INVALID_COMMAND'; END IF;
 IF v.active_since IS NOT NULL THEN
  UPDATE app.mock_interview_sessions SET elapsed_seconds=elapsed_seconds+GREATEST(0,EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer) WHERE id=p_id;
 END IF;
 IF p_command IN ('finish','text','pause') THEN
  UPDATE app.voice_sessions SET state=CASE p_command WHEN 'finish' THEN 'ended' WHEN 'text' THEN 'text' ELSE 'paused' END,
   active_since=NULL,activity='idle',error_code=NULL,command=p_command,command_id=p_key,command_version=command_version+1,updated_at=clock_timestamp() WHERE session_id=p_id;
  UPDATE app.mock_interview_sessions SET status=CASE p_command WHEN 'finish' THEN 'ended' WHEN 'text' THEN 'needs_attention' ELSE 'paused' END,
   interaction_mode=CASE WHEN p_command='text' THEN 'text' ELSE 'voice' END,
   finished_at=CASE WHEN p_command='finish' THEN clock_timestamp() ELSE finished_at END,
   error_code=CASE WHEN p_command='text' THEN 'VOICE_TEXT_CONTINUE' ELSE NULL END,
   waiting_since=NULL,current_job_id=NULL,row_version=row_version+1 WHERE id=p_id;
  IF p_command='finish' AND (v.lease IS NULL OR v.lease_until<clock_timestamp()) THEN PERFORM app.mock_reports_enqueue(p_id); END IF;
 ELSE
  IF v.state NOT IN ('active','paused','recovering') OR v.lease_until<clock_timestamp() THEN RAISE EXCEPTION 'VOICE_RECONNECT_REQUIRED'; END IF;
  IF p_command='retry' AND v.state<>'recovering' THEN RAISE EXCEPTION 'VOICE_INVALID_COMMAND'; END IF;
  UPDATE app.voice_sessions SET state='active',active_since=clock_timestamp(),error_code=NULL,
   command=p_command,command_id=p_key,command_version=command_version+1 WHERE session_id=p_id;
  UPDATE app.mock_interview_sessions SET status='waiting_user',error_code=NULL,row_version=row_version+1 WHERE id=p_id;
 END IF;
 PERFORM app.mock_event(p_id,'voice_state',NULL,'{}');
 RETURN app.voice_snapshot(p_id);
END $$;

CREATE FUNCTION app.voice_runtime(p_id uuid,p_epoch bigint,p_lease uuid,p_op text,p jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE v app.voice_sessions;s app.mock_interview_sessions;g app.voice_generations;t app.voice_transcripts;
 cfg app.speech_configs;mid uuid;root uuid;seq bigint;body text;piece text;act text;part integer;ids uuid[];ctx jsonb; BEGIN
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=p_id FOR UPDATE;
 SELECT * INTO v FROM app.voice_sessions WHERE session_id=p_id FOR UPDATE;
 IF v.session_id IS NULL OR v.epoch<>p_epoch OR s.deleted_at IS NOT NULL THEN RAISE EXCEPTION 'VOICE_LEASE_LOST' USING ERRCODE='42501'; END IF;
 IF p_op='claim' THEN
  IF v.state<>'connecting' OR v.lease IS NOT NULL OR v.claim_secret IS DISTINCT FROM (p->>'secret')::uuid
    OR v.runtime_id IS DISTINCT FROM (p->>'runtime_id')::uuid OR v.lease_until<clock_timestamp() THEN RAISE EXCEPTION 'VOICE_LEASE_LOST' USING ERRCODE='42501'; END IF;
  UPDATE app.voice_sessions SET lease=p_lease,lease_until=clock_timestamp()+interval '30 seconds',state='active',activity='listening',
   connected_at=clock_timestamp(),active_since=clock_timestamp() WHERE session_id=p_id RETURNING * INTO v;
  UPDATE app.mock_interview_sessions SET status='waiting_user',error_code=NULL WHERE id=p_id;
 ELSIF v.lease IS DISTINCT FROM p_lease OR v.lease_until<clock_timestamp() THEN RAISE EXCEPTION 'VOICE_LEASE_LOST' USING ERRCODE='42501'; END IF;
 IF p_op='poll' THEN
  UPDATE app.voice_sessions SET lease_until=clock_timestamp()+interval '30 seconds',updated_at=clock_timestamp() WHERE session_id=p_id;
  IF v.state NOT IN ('ended','text') AND (NOT app.personalization_valid(s.bundle_id) OR NOT app.mock_sources_valid(s.id)
   OR NOT EXISTS(SELECT 1 FROM app.speech_configs WHERE id=v.config_id AND enabled AND row_version=v.config_version)
   OR app.model_execution_hash(s.model_config_id) IS DISTINCT FROM v.model_hash) THEN
   UPDATE app.voice_sessions SET state='recovering',error_code='VOICE_INPUT_CHANGED' WHERE session_id=p_id;
   RETURN jsonb_build_object('state','recovering','error_code','VOICE_INPUT_CHANGED');
  END IF;
  RETURN jsonb_build_object('state',v.state,'command',v.command,'command_id',v.command_id,'command_version',v.command_version,'error_code',v.error_code,
   'remaining_seconds',GREATEST(0,s.minutes*60-s.elapsed_seconds-CASE WHEN v.active_since IS NOT NULL AND v.state='active' THEN EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer ELSE 0 END));
 END IF;
 IF p_op='release' THEN
  IF v.active_since IS NOT NULL THEN UPDATE app.mock_interview_sessions SET elapsed_seconds=elapsed_seconds+GREATEST(0,EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer) WHERE id=p_id; END IF;
  UPDATE app.voice_sessions SET state=CASE WHEN state IN ('ended','text','paused') THEN state ELSE 'recovering' END,
   active_since=NULL,lease_until=clock_timestamp(),activity='idle',error_code=COALESCE(error_code,'VOICE_DISCONNECTED') WHERE session_id=p_id;
  UPDATE app.voice_generations SET status='outcome_unknown',delivery=CASE WHEN delivery='none' THEN 'unknown' ELSE delivery END
   WHERE session_id=p_id AND epoch=p_epoch AND status IN ('started','streaming');
  IF s.status='ended' THEN PERFORM app.mock_reports_enqueue(p_id); END IF;
  RETURN '{}';
 END IF;
 IF p_op='finish' THEN
  UPDATE app.voice_sessions SET state='ended',activity='idle',updated_at=clock_timestamp() WHERE session_id=p_id;
  UPDATE app.mock_interview_sessions SET status='ended',finished_at=clock_timestamp(),row_version=row_version+1 WHERE id=p_id;
  RETURN '{}';
 END IF;
 IF v.state NOT IN ('active','recovering') AND p_op NOT IN ('delivery','failure') THEN RETURN NULL; END IF;
 IF p_op='unbound' THEN
  RETURN COALESCE((SELECT jsonb_agg(jsonb_build_object('id',answer_id,'body',body) ORDER BY created_at) FROM app.voice_transcripts WHERE session_id=p_id AND cardinality(message_ids)=0),'[]');
 END IF;
 IF p_op IN ('claim','context') THEN
  SELECT * INTO cfg FROM app.speech_configs WHERE id=v.config_id AND enabled AND row_version=v.config_version;
  IF cfg.id IS NULL OR NOT app.personalization_valid(s.bundle_id) OR app.model_execution_hash(s.model_config_id) IS DISTINCT FROM v.model_hash THEN RAISE EXCEPTION 'VOICE_CONFIG_CHANGED'; END IF;
  SELECT context INTO ctx FROM app.personalization_bundles WHERE id=s.bundle_id;
  RETURN jsonb_build_object('session',(to_jsonb(s)-'payload_hash'-'request_key')||jsonb_build_object('elapsed_seconds',s.elapsed_seconds+CASE WHEN v.active_since IS NOT NULL AND v.state='active' THEN GREATEST(0,EXTRACT(epoch FROM clock_timestamp()-v.active_since)::integer) ELSE 0 END),'personalization',ctx,
   'speech',to_jsonb(cfg)-'key_hint','model',(SELECT to_jsonb(m) FROM app.model_configs m WHERE m.id=s.model_config_id AND m.enabled AND m.deleted_at IS NULL),
   'bank',COALESCE((SELECT jsonb_agg(b) FROM jsonb_array_elements(v.bank) b WHERE EXISTS(
    SELECT 1 FROM app.questions q JOIN app.occurrence_question_links l ON l.question_id=q.id AND l.status='accepted' AND l.valid_to IS NULL
    JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.invalidated_at IS NULL AND o.review_state='approved'
    JOIN app.extraction_jobs x ON x.id=o.extraction_job_id AND x.status='approved'
    JOIN app.documents d ON d.id=x.document_id AND d.deleted_at IS NULL AND d.current_version_id=x.document_version_id AND d.publication_state<>'withdrawn' AND d.license_state<>'revoked'
    WHERE q.id=(b->>'id')::uuid AND q.owner_user_id=v.owner_user_id AND q.current_version_id=(b->>'version_id')::uuid AND q.deleted_at IS NULL AND q.status='approved')),'[]'),
   'messages',COALESCE((SELECT jsonb_agg(to_jsonb(m) ORDER BY m.sequence_no) FROM app.mock_interview_messages m WHERE m.session_id=p_id),'[]'),
   'generations',COALESCE((SELECT jsonb_agg(jsonb_build_object('question_id',q.question_id,'control',q.control,'delivery',q.delivery,'status',q.status) ORDER BY q.created_at) FROM app.voice_generations q WHERE q.session_id=p_id),'[]'));
 ELSIF p_op='start' THEN
  IF v.state<>'active' THEN RETURN NULL; END IF;
  INSERT INTO app.voice_generations(id,workspace_id,owner_user_id,session_id,epoch,question_id)
   VALUES((p->>'id')::uuid,v.workspace_id,v.owner_user_id,p_id,p_epoch,(p->>'question_id')::uuid);
  UPDATE app.voice_sessions SET generation_id=(p->>'id')::uuid,activity='generating' WHERE session_id=p_id;
  RETURN '{}';
 ELSIF p_op='cancelled' THEN
  UPDATE app.voice_generations SET status='interrupted',delivery='none',usage=COALESCE(p->'usage','{}'),updated_at=clock_timestamp()
   WHERE id=(p->>'id')::uuid AND session_id=p_id AND epoch=p_epoch AND status='started';
  RETURN '{}';
 ELSIF p_op='output' THEN
  IF v.generation_id IS DISTINCT FROM (p->>'id')::uuid OR v.state<>'active' THEN RETURN NULL; END IF;
  act:=p->'control'->>'action';
  IF act NOT IN ('ask_new','transition','follow_up','clarify','answer_candidate','conclude') OR jsonb_typeof(p->'body')<>'string' OR length(p->>'body')>2500
   OR p->'control'->>'source_mode'<>'generated' OR p->'control'->'source_ids'<>'[]'::jsonb THEN RAISE EXCEPTION 'VOICE_INVALID_OUTPUT'; END IF;
  UPDATE app.voice_generations SET control=p->'control',generated=p->>'body',status='streaming',usage=COALESCE(p->'usage','{}'),updated_at=clock_timestamp()
   WHERE id=(p->>'id')::uuid AND session_id=p_id AND epoch=p_epoch;
  RETURN '{}';
 ELSIF p_op='delivery' THEN
  SELECT * INTO g FROM app.voice_generations WHERE id=(p->>'id')::uuid AND session_id=p_id AND epoch=p_epoch FOR UPDATE;
  IF g.id IS NULL OR g.control IS NULL OR (p->>'delivery') NOT IN ('partial','complete','none','unknown') THEN RETURN NULL; END IF;
  body:=COALESCE(p->>'body','');
  IF left(g.generated,length(body))<>body OR length(body)<length(g.delivered) THEN RAISE EXCEPTION 'VOICE_INVALID_DELIVERY'; END IF;
 IF g.status IN ('complete','interrupted') THEN RETURN jsonb_build_object('question_id',g.question_id); END IF;
  UPDATE app.voice_generations SET delivered=body,delivery=p->>'delivery',usage=usage||COALESCE(p->'usage','{}'),status=CASE WHEN p->>'delivery'='complete' THEN 'complete' ELSE 'interrupted' END,
   updated_at=clock_timestamp() WHERE id=g.id;
 IF body<>'' AND (v.state NOT IN ('text','ended') OR (v.state='ended' AND s.report_status='not_requested')) THEN
   act:=g.control->>'action';mid:=g.question_id;
   root:=CASE WHEN act IN ('ask_new','transition') OR s.current_question_id IS NULL THEN mid ELSE (SELECT root_id FROM app.mock_interview_messages WHERE id=s.current_question_id AND session_id=p_id) END;
   SELECT COALESCE(max(sequence_no),0)+1 INTO seq FROM app.mock_interview_messages WHERE session_id=p_id;
   INSERT INTO app.mock_interview_messages(id,workspace_id,owner_user_id,session_id,sequence_no,role,body,action,topic,root_id,parent_id,intent)
    VALUES(mid,v.workspace_id,v.owner_user_id,p_id,seq,'assistant',body,act,g.control->>'topic',root,s.current_question_id,
     CASE WHEN p->>'delivery'='complete' THEN 'answer' ELSE 'partial_question' END) ON CONFLICT(id) DO NOTHING;
   UPDATE app.mock_interview_sessions SET current_question_id=mid,turn_count=turn_count+CASE WHEN act IN ('ask_new','transition','follow_up') AND p->>'delivery'='complete' THEN 1 ELSE 0 END,
    status=CASE WHEN status IN ('ended','cancelled','paused') THEN status ELSE 'waiting_user' END,row_version=row_version+1,
    coverage=CASE WHEN p->>'delivery'='complete' THEN coverage||jsonb_build_object(COALESCE(g.control->>'area','project'),'explored') ELSE coverage END WHERE id=p_id;
   IF act='conclude' AND p->>'delivery'='complete' THEN
    UPDATE app.voice_sessions SET state='ended' WHERE session_id=p_id;
    UPDATE app.mock_interview_sessions SET status='ended',finished_at=clock_timestamp() WHERE id=p_id;
    PERFORM app.mock_reports_enqueue(p_id);
   END IF;
  END IF;
  UPDATE app.voice_sessions SET activity='listening' WHERE session_id=p_id;
  PERFORM app.mock_event(p_id,'voice_turn',NULL,'{}');
  RETURN jsonb_build_object('question_id',g.question_id);
 ELSIF p_op='answer' THEN
  IF v.state<>'active' THEN RETURN NULL; END IF;
  SELECT * INTO t FROM app.voice_transcripts WHERE answer_id=(p->>'id')::uuid AND session_id=p_id;
  IF t.answer_id IS NOT NULL THEN RETURN to_jsonb(t); END IF;
  body:=btrim(p->>'body');
  IF body IS NULL OR length(body) NOT BETWEEN 1 AND 32000 THEN RAISE EXCEPTION 'VOICE_ANSWER_LIMIT'; END IF;
  root:=(SELECT root_id FROM app.mock_interview_messages WHERE id=s.current_question_id AND session_id=p_id);
  ids:='{}';
  IF root IS NOT NULL THEN
   FOR part IN 0..((length(body)-1)/8000) LOOP
    piece:=substr(body,part*8000+1,8000);mid:=gen_random_uuid();ids:=array_append(ids,mid);
    SELECT COALESCE(max(sequence_no),0)+1 INTO seq FROM app.mock_interview_messages WHERE session_id=p_id;
    INSERT INTO app.mock_interview_messages(id,workspace_id,owner_user_id,session_id,sequence_no,role,body,topic,root_id,parent_id,intent,submission_key)
     VALUES(mid,v.workspace_id,v.owner_user_id,p_id,seq,'user',piece,COALESCE((SELECT topic FROM app.mock_interview_messages WHERE id=s.current_question_id),''),root,s.current_question_id,
      CASE WHEN (SELECT intent FROM app.mock_interview_messages WHERE id=s.current_question_id)='partial_question' THEN 'clarify' ELSE 'answer' END,mid);
   END LOOP;
  END IF;
  INSERT INTO app.voice_transcripts(answer_id,workspace_id,owner_user_id,session_id,epoch,body,message_ids)
   VALUES((p->>'id')::uuid,v.workspace_id,v.owner_user_id,p_id,p_epoch,body,ids) RETURNING * INTO t;
  UPDATE app.mock_interview_sessions SET row_version=row_version+1 WHERE id=p_id;
  PERFORM app.mock_event(p_id,'voice_answer',NULL,'{}');
  RETURN to_jsonb(t);
 ELSIF p_op='failure' THEN
  UPDATE app.voice_sessions SET state=CASE WHEN state IN ('ended','text','paused') THEN state ELSE 'recovering' END,activity='idle',error_code=left(p->>'code',80) WHERE session_id=p_id;
  UPDATE app.mock_interview_sessions SET status='needs_attention',error_code=left(p->>'code',80),row_version=row_version+1 WHERE id=p_id AND status NOT IN ('ended','cancelled','paused');
  IF v.generation_id IS NOT NULL THEN UPDATE app.voice_generations SET status='outcome_unknown',error_code=left(p->>'code',80),usage=COALESCE(p->'usage',usage) WHERE id=v.generation_id AND status NOT IN ('complete','interrupted'); END IF;
  PERFORM app.mock_event(p_id,'voice_error',NULL,'{}');RETURN '{}';
 END IF;
 RAISE EXCEPTION 'VOICE_INVALID_OPERATION';
END $$;

CREATE FUNCTION app.voice_correct(p_id uuid,p_epoch bigint,p_answer uuid,p_revision bigint,p_body text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE v app.voice_sessions;t app.voice_transcripts;i integer; BEGIN
 SELECT * INTO v FROM app.voice_sessions WHERE session_id=p_id AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() FOR UPDATE;
 IF v.session_id IS NULL OR v.epoch<>p_epoch OR v.state NOT IN ('active','paused','recovering') THEN RAISE EXCEPTION 'VOICE_STALE_CONNECTION'; END IF;
 SELECT * INTO t FROM app.voice_transcripts WHERE answer_id=p_answer AND session_id=p_id FOR UPDATE;
 IF t.answer_id IS NULL OR t.revision<>p_revision OR length(btrim(p_body)) NOT BETWEEN 1 AND 32000 THEN RAISE EXCEPTION 'VOICE_CORRECTION_CONFLICT'; END IF;
 -- Preserve each original message body in the transcript revision audit event.
 PERFORM app.mock_event(p_id,'voice_correction',NULL,jsonb_build_object('answer_id',p_answer,'revision',t.revision,'previous_body',t.body));
 FOR i IN 1..COALESCE(array_length(t.message_ids,1),0) LOOP
  UPDATE app.mock_interview_messages SET body=CASE WHEN i=1 THEN left(p_body,8000) ELSE '[本回答已修订，见首段及语音转录]' END WHERE id=t.message_ids[i];
 END LOOP;
 IF length(p_body)>8000 THEN RAISE EXCEPTION 'VOICE_CORRECTION_LIMIT'; END IF;
 UPDATE app.voice_transcripts SET body=p_body,revision=revision+1,updated_at=clock_timestamp() WHERE answer_id=p_answer RETURNING * INTO t;
 UPDATE app.voice_sessions SET command='correction',command_id=gen_random_uuid(),command_version=command_version+1 WHERE session_id=p_id;
 RETURN jsonb_build_object('answer_id',t.answer_id,'revision',t.revision,'body',t.body);
END $$;

DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text sig,proname FROM pg_proc WHERE pronamespace='app'::regnamespace
 AND proname IN ('voice_heartbeat','voice_snapshot','voice_connect','voice_command','voice_runtime','voice_correct') LOOP
  EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor';
  EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC';
  IF f.proname IN ('voice_heartbeat','voice_runtime') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_voice';
  ELSE EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_app'; END IF;
 END LOOP;
END $$;
