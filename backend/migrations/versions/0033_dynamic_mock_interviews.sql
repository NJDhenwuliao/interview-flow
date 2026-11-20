CREATE TABLE app.mock_interview_sessions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,
 role text NOT NULL CHECK(length(role) BETWEEN 1 AND 200),company text NOT NULL DEFAULT '',jd text NOT NULL DEFAULT '' CHECK(length(jd)<=6000),
 minutes integer NOT NULL CHECK(minutes IN (15,30,45)),use_bank boolean NOT NULL DEFAULT true,
 status text NOT NULL DEFAULT 'preparing' CHECK(status IN ('preparing','waiting_user','generating','paused','needs_attention','ended','cancelled')),
 paused_from text,current_question_id uuid,current_job_id uuid,bundle_id uuid,model_config_id uuid NOT NULL,
 blueprint jsonb NOT NULL DEFAULT '{}',coverage jsonb NOT NULL DEFAULT '{}',
 row_version bigint NOT NULL DEFAULT 1,epoch bigint NOT NULL DEFAULT 1,turn_count integer NOT NULL DEFAULT 0,
 followup_count integer NOT NULL DEFAULT 0,elapsed_seconds integer NOT NULL DEFAULT 0,waiting_since timestamptz,
 error_code text,report_status text NOT NULL DEFAULT 'not_requested',summary jsonb,
 request_key uuid NOT NULL,payload_hash text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),finished_at timestamptz,deleted_at timestamptz,
 UNIQUE(workspace_id,owner_user_id,id),UNIQUE(owner_user_id,request_key),
 FOREIGN KEY(workspace_id,owner_user_id) REFERENCES app.personalization_settings(workspace_id,owner_user_id),
 FOREIGN KEY(workspace_id,model_config_id) REFERENCES app.model_configs(workspace_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,bundle_id) REFERENCES app.personalization_bundles(workspace_id,owner_user_id,id));
CREATE TABLE app.mock_interview_messages (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,
 sequence_no bigint NOT NULL,role text NOT NULL CHECK(role IN ('user','assistant')),body text NOT NULL CHECK(length(body) BETWEEN 1 AND 8000),
 action text NOT NULL DEFAULT 'answer',topic text NOT NULL DEFAULT '',root_id uuid,parent_id uuid,job_id uuid,
 source_mode text NOT NULL DEFAULT 'generated',sources jsonb NOT NULL DEFAULT '[]',intent text NOT NULL DEFAULT 'answer',submission_key uuid,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(session_id,sequence_no),UNIQUE(job_id),UNIQUE(session_id,submission_key),UNIQUE(workspace_id,owner_user_id,session_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));
CREATE TABLE app.mock_interview_decisions (
 job_id uuid PRIMARY KEY,workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,
 result jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));
CREATE TABLE app.mock_interview_drafts (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid PRIMARY KEY,question_id uuid,
 body text NOT NULL DEFAULT '' CHECK(length(body)<=8000),row_version bigint NOT NULL DEFAULT 1,updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));
CREATE TABLE app.mock_interview_events (
 sequence_no bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,
 job_id uuid,kind text NOT NULL,data jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));
CREATE INDEX mock_events_stream ON app.mock_interview_events(session_id,sequence_no);
CREATE TABLE app.mock_interview_reviews (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,root_id uuid NOT NULL,
 job_id uuid NOT NULL,result jsonb,PRIMARY KEY(session_id,root_id),UNIQUE(job_id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));
CREATE TABLE app.coaching_checkpoints (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,job_id uuid NOT NULL,checkpoint_id text NOT NULL,
 namespace text NOT NULL,parent_id text,payload jsonb NOT NULL,metadata jsonb NOT NULL,writes jsonb NOT NULL DEFAULT '[]',
 PRIMARY KEY(job_id,namespace,checkpoint_id),FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id));
CREATE TABLE app.mock_interview_receipts (
 workspace_id uuid NOT NULL,owner_user_id uuid NOT NULL,session_id uuid NOT NULL,request_key uuid NOT NULL,payload_hash text NOT NULL,
 PRIMARY KEY(owner_user_id,request_key),FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id));

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['mock_interview_sessions','mock_interview_messages','mock_interview_decisions','mock_interview_drafts','mock_interview_events','mock_interview_reviews','coaching_checkpoints','mock_interview_receipts'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t); EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON app.%I TO interviewflow_auth_executor',t);
  EXECUTE format('CREATE POLICY executor ON app.%I TO interviewflow_auth_executor USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY owner ON app.%I TO interviewflow_app USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()) WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())',t);
 END LOOP;
END $$;
GRANT SELECT,INSERT,UPDATE ON app.mock_interview_sessions,app.mock_interview_messages,app.mock_interview_drafts,app.mock_interview_receipts TO interviewflow_app;
GRANT SELECT ON app.mock_interview_events,app.mock_interview_reviews TO interviewflow_app;
CREATE INDEX mock_session_page ON app.mock_interview_sessions(owner_user_id,created_at DESC,id DESC) WHERE deleted_at IS NULL;

CREATE FUNCTION app.mock_event(p_id uuid,p_kind text,p_job uuid,p_data jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 INSERT INTO app.mock_interview_events(workspace_id,owner_user_id,session_id,job_id,kind,data)
 SELECT workspace_id,owner_user_id,id,p_job,p_kind,p_data FROM app.mock_interview_sessions WHERE id=p_id AND deleted_at IS NULL;
END $$;

CREATE FUNCTION app.mock_reports_enqueue(p_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.mock_interview_sessions;r record;jid uuid;ctx jsonb;b uuid;epoch_value bigint; BEGIN
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=p_id FOR UPDATE;
 IF s.deleted_at IS NOT NULL OR s.status<>'ended' OR s.report_status<>'not_requested' THEN RETURN; END IF;
 SELECT revocation_epoch INTO epoch_value FROM app.personalization_settings WHERE owner_user_id=s.owner_user_id;
 ctx:='{}';
 IF app.personalization_valid(s.bundle_id) THEN SELECT context-'memories' INTO ctx FROM app.personalization_bundles WHERE id=s.bundle_id; END IF;
 INSERT INTO app.personalization_bundles(workspace_id,owner_user_id,purpose,revocation_epoch,context)
 VALUES(s.workspace_id,s.owner_user_id,'mock_grading',epoch_value,COALESCE(ctx,'{}')) RETURNING id INTO b;
 FOR r IN SELECT a.id,a.topic,a.body FROM app.mock_interview_messages a WHERE a.session_id=s.id AND a.role='assistant' AND a.root_id=a.id
 AND EXISTS(SELECT 1 FROM app.mock_interview_messages u WHERE u.session_id=s.id AND u.role='user' AND u.root_id=a.id AND u.intent='answer') ORDER BY a.sequence_no LOOP
  jid:=gen_random_uuid();
  INSERT INTO app.coaching_jobs(id,workspace_id,owner_user_id,kind,resource_id,request_key,payload_hash,payload,bundle_id,model_config_id,execution_hash,revocation_epoch)
  VALUES(jid,s.workspace_id,s.owner_user_id,'mock_review',s.id,jid,'report',jsonb_build_object('epoch',s.epoch,'root_id',r.id,'topic',r.topic,
  'target',jsonb_build_object('role',s.role,'company',s.company,'jd',s.jd),'blueprint',s.blueprint,
  'messages',(SELECT jsonb_agg(jsonb_build_object('id',id,'role',role,'body',body,'intent',intent) ORDER BY sequence_no) FROM app.mock_interview_messages WHERE session_id=s.id AND root_id=r.id)),b,s.model_config_id,app.model_execution_hash(s.model_config_id),epoch_value);
  INSERT INTO app.mock_interview_reviews VALUES(s.workspace_id,s.owner_user_id,s.id,r.id,jid,NULL);
 END LOOP;
 UPDATE app.mock_interview_sessions SET report_status=CASE WHEN EXISTS(SELECT 1 FROM app.mock_interview_reviews WHERE session_id=s.id) THEN 'running' ELSE 'ready' END WHERE id=s.id;
 PERFORM app.memory_collect('mock',s.id,s.owner_user_id);
END $$;

CREATE FUNCTION app.mock_progress(p_id uuid,p_lease uuid,p_text text) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.mock_interview_sessions; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=j.resource_id;
 IF j.status<>'running' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() OR s.deleted_at IS NOT NULL OR s.status IN ('ended','cancelled','paused')
 OR s.epoch IS DISTINCT FROM (j.payload->>'epoch')::bigint OR NOT app.coaching_valid(j.id) THEN RETURN false; END IF;
 PERFORM app.mock_event(s.id,'speech_progress',j.id,jsonb_build_object('text',left(p_text,2500)));
 RETURN true; END $$;

CREATE FUNCTION app.mock_publish(p_id uuid,p_lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.mock_interview_sessions;r jsonb;mid uuid;root uuid;seq bigint;act text;src jsonb; BEGIN
 SELECT resource_id INTO j.resource_id FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=j.resource_id FOR UPDATE;
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id FOR UPDATE;
 IF j.status='succeeded' THEN RETURN true; END IF;
 IF j.status<>'saved' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() THEN RETURN false; END IF;
 IF s.deleted_at IS NOT NULL OR s.status='cancelled' OR s.epoch IS DISTINCT FROM (j.payload->>'epoch')::bigint OR NOT app.coaching_valid(j.id) THEN
  UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED' WHERE id=j.id; RETURN false; END IF;
 r:=j.result;
 IF j.kind IN ('mock_prepare','mock_turn') THEN
  IF s.status='paused' THEN UPDATE app.coaching_jobs SET not_before=clock_timestamp()+interval '2 seconds' WHERE id=j.id; RETURN false; END IF;
  IF s.status='ended' OR s.current_job_id IS DISTINCT FROM j.id THEN UPDATE app.coaching_jobs SET status='cancelled' WHERE id=j.id; RETURN false; END IF;
  act:=r->'control'->>'action';
  IF act IS NULL OR NOT ((j.payload->'allowed_actions') ? act) OR jsonb_typeof(r->'utterance') IS DISTINCT FROM 'string' OR length(btrim(r->>'utterance')) NOT BETWEEN 1 AND 2500 THEN RAISE EXCEPTION 'INVALID_TURN'; END IF;
  IF jsonb_typeof(r->'control'->'source_ids') IS DISTINCT FROM 'array' THEN RAISE EXCEPTION 'INVALID_TURN'; END IF;
  FOR src IN SELECT value FROM jsonb_array_elements(r->'control'->'source_ids') LOOP
   IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(j.payload->'bank') b WHERE b->>'id'=src#>>'{}') THEN RAISE EXCEPTION 'INVALID_SOURCE'; END IF;
  END LOOP;
  mid:=gen_random_uuid(); root:=CASE WHEN act IN ('ask_new','transition') OR s.current_question_id IS NULL THEN mid ELSE
   (SELECT root_id FROM app.mock_interview_messages WHERE id=s.current_question_id AND session_id=s.id) END;
  SELECT COALESCE(max(sequence_no),0)+1 INTO seq FROM app.mock_interview_messages WHERE session_id=s.id;
  INSERT INTO app.mock_interview_messages(id,workspace_id,owner_user_id,session_id,sequence_no,role,body,action,topic,root_id,parent_id,job_id,source_mode,sources)
  VALUES(mid,s.workspace_id,s.owner_user_id,s.id,seq,'assistant',r->>'utterance',act,r->'control'->>'topic',root,s.current_question_id,j.id,
    r->'control'->>'source_mode',COALESCE((SELECT jsonb_agg(b) FROM jsonb_array_elements(j.payload->'bank') b WHERE (r->'control'->'source_ids') ? (b->>'id')),'[]'));
  INSERT INTO app.mock_interview_decisions VALUES(j.id,s.workspace_id,s.owner_user_id,s.id,r,now());
  UPDATE app.mock_interview_sessions SET status=CASE WHEN act='conclude' THEN 'ended' ELSE 'waiting_user' END,
   blueprint=CASE WHEN j.kind='mock_prepare' THEN r->'blueprint' ELSE blueprint END,coverage=coverage||COALESCE(r->'coverage_delta','{}'),
   current_question_id=CASE WHEN act='conclude' THEN NULL ELSE mid END,current_job_id=NULL,
   turn_count=turn_count+1,followup_count=CASE WHEN act IN ('follow_up','clarify') THEN followup_count+1 ELSE 0 END,
   waiting_since=CASE WHEN act='conclude' THEN NULL ELSE clock_timestamp() END,
   finished_at=CASE WHEN act='conclude' THEN clock_timestamp() ELSE finished_at END,row_version=row_version+1,error_code=NULL WHERE id=s.id;
  PERFORM app.mock_event(s.id,'turn_committed',j.id,jsonb_build_object('message_id',mid));
  IF act='conclude' THEN PERFORM app.mock_reports_enqueue(s.id); END IF;
 ELSIF j.kind='mock_review' THEN
  IF s.status<>'ended' THEN RETURN false; END IF;
  IF jsonb_typeof(r->'score') IS DISTINCT FROM 'number' OR (r->>'score')::numeric NOT BETWEEN 0 AND 10
   OR ((r->>'score')::numeric<8 AND (jsonb_array_length(r->'shortcomings')=0 OR length(btrim(r->>'improved_answer'))=0)) THEN RAISE EXCEPTION 'INVALID_REVIEW'; END IF;
  UPDATE app.mock_interview_reviews SET result=r WHERE job_id=j.id;
  UPDATE app.mock_interview_sessions SET report_status=CASE WHEN NOT EXISTS(SELECT 1 FROM app.mock_interview_reviews WHERE session_id=s.id AND result IS NULL) THEN 'ready' ELSE 'partial' END WHERE id=s.id;
  PERFORM app.mock_event(s.id,'report_progress',j.id,'{}');
 ELSIF j.kind='mock_explain' THEN
  PERFORM app.mock_event(s.id,'explanation_ready',j.id,jsonb_build_object('job_id',j.id));
 END IF;
 UPDATE app.coaching_jobs SET status='succeeded' WHERE id=j.id;
 RETURN true; END $$;

CREATE FUNCTION app.coaching_checkpoint(p_id uuid,p_lease uuid,p_op text,p jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;r app.coaching_checkpoints; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id;
 IF j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() OR j.status NOT IN ('running','saved','succeeded','failed','outcome_unknown') OR p->>'thread_id'<>j.id::text THEN RAISE EXCEPTION 'Invalid checkpoint lease' USING ERRCODE='42501'; END IF;
 IF p_op='put' THEN
  INSERT INTO app.coaching_checkpoints VALUES(j.workspace_id,j.owner_user_id,j.id,p->>'checkpoint_id',COALESCE(p->>'namespace',''),p->>'parent_id',p->'payload',p->'metadata','[]') ON CONFLICT DO NOTHING; RETURN '{}';
 ELSIF p_op='writes' THEN
  UPDATE app.coaching_checkpoints SET writes=writes||COALESCE((SELECT jsonb_agg(x||jsonb_build_object('task_id',p->>'task_id')) FROM jsonb_array_elements(p->'writes') x),'[]')
  WHERE job_id=j.id AND checkpoint_id=p->>'checkpoint_id' AND namespace=COALESCE(p->>'namespace',''); RETURN '{}';
 ELSIF p_op='get' THEN
  SELECT * INTO r FROM app.coaching_checkpoints WHERE job_id=j.id AND namespace=COALESCE(p->>'namespace','') AND (p->>'checkpoint_id' IS NULL OR checkpoint_id=p->>'checkpoint_id') ORDER BY checkpoint_id DESC LIMIT 1;
  RETURN CASE WHEN r.job_id IS NULL THEN NULL ELSE to_jsonb(r) END;
 ELSIF p_op='list' THEN
  RETURN COALESCE((SELECT jsonb_agg(to_jsonb(x)) FROM (SELECT * FROM app.coaching_checkpoints WHERE job_id=j.id AND namespace=COALESCE(p->>'namespace','') ORDER BY checkpoint_id DESC LIMIT 30) x),'[]');
 END IF; RAISE EXCEPTION 'Invalid checkpoint operation'; END $$;

CREATE FUNCTION app.mock_finish_request(p_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM app.mock_interview_sessions WHERE id=p_id AND owner_user_id=app.request_user_id() AND status='ended') THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
 PERFORM app.mock_reports_enqueue(p_id);
END $$;
CREATE FUNCTION app.coaching_retry_link(p_old uuid,p_new uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE a app.coaching_jobs;b app.coaching_jobs; BEGIN
 SELECT * INTO a FROM app.coaching_jobs WHERE id=p_old AND owner_user_id=app.request_user_id();
 SELECT * INTO b FROM app.coaching_jobs WHERE id=p_new AND owner_user_id=app.request_user_id() FOR UPDATE;
 IF a.id IS NULL OR b.id IS NULL OR a.resource_id IS DISTINCT FROM b.resource_id OR a.kind<>b.kind OR a.status NOT IN ('failed','outcome_unknown','invalidated') OR a.attempt>=3 THEN RAISE EXCEPTION 'INVALID_RETRY'; END IF;
 UPDATE app.coaching_jobs SET attempt=a.attempt+1 WHERE id=b.id;
END $$;
DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text AS sig,proname FROM pg_proc WHERE pronamespace='app'::regnamespace AND proname IN ('mock_event','mock_reports_enqueue','mock_progress','mock_publish','coaching_checkpoint','mock_finish_request','coaching_retry_link') LOOP
 EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor'; EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC';
 IF f.proname IN ('mock_progress','mock_publish','coaching_checkpoint') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_worker'; END IF;
 IF f.proname IN ('mock_finish_request','coaching_retry_link') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_app'; END IF;
 END LOOP; END $$;
