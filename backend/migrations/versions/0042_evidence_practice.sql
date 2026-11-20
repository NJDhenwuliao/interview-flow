ALTER TABLE app.coaching_jobs DROP CONSTRAINT coaching_jobs_kind_check;
ALTER TABLE app.coaching_jobs ADD CONSTRAINT coaching_jobs_kind_check
 CHECK(kind IN ('memory','mock_prepare','mock_turn','mock_review','mock_summary','mock_explain','practice_assess'));

CREATE TABLE app.practice_targets (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL, owner_user_id uuid NOT NULL,
 session_id uuid NOT NULL, root_id uuid NOT NULL, review_id uuid NOT NULL,
 criterion text NOT NULL CHECK(criterion IN ('recovery','tradeoff','measurement','original')),
 rubric_version smallint NOT NULL CHECK(rubric_version>0), question_id uuid NOT NULL, anchor_id uuid,
 start_cp integer, end_cp integer,
 disposition text NOT NULL DEFAULT 'active' CHECK(disposition IN ('active','saved','dismissed','archived')),
 reference_seen boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(owner_user_id,review_id,criterion,rubric_version), UNIQUE(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id) REFERENCES app.mock_interview_sessions(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id,root_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id,question_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,session_id,anchor_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,review_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id),
 CHECK((criterion='original' AND anchor_id IS NULL AND start_cp IS NULL AND end_cp IS NULL)
   OR (criterion<>'original' AND anchor_id IS NOT NULL AND start_cp IS NOT NULL AND end_cp IS NOT NULL AND start_cp>=0 AND end_cp>start_cp))
);
CREATE INDEX practice_target_owner_recent ON app.practice_targets(owner_user_id,updated_at DESC,id DESC);
CREATE INDEX practice_target_session ON app.practice_targets(session_id);

CREATE TABLE app.practice_attempts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL, owner_user_id uuid NOT NULL, target_id uuid NOT NULL,
 body text NOT NULL DEFAULT '' CHECK(length(body)<=8000), assistance smallint NOT NULL DEFAULT 0 CHECK(assistance BETWEEN 0 AND 3),
 row_version bigint NOT NULL DEFAULT 1, job_id uuid UNIQUE,
 request_key uuid, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(target_id,request_key),
 FOREIGN KEY(workspace_id,owner_user_id,target_id) REFERENCES app.practice_targets(workspace_id,owner_user_id,id),
 FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id)
);
CREATE UNIQUE INDEX practice_attempt_one_draft ON app.practice_attempts(target_id) WHERE job_id IS NULL;
CREATE INDEX practice_attempt_history ON app.practice_attempts(target_id,created_at DESC,id DESC);

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['practice_targets','practice_attempts'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY executor ON app.%I TO interviewflow_auth_executor USING(true) WITH CHECK(true)',t);
  EXECUTE format('CREATE POLICY owner ON app.%I TO interviewflow_app USING(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()) WITH CHECK(workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id())',t);
  EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON app.%I TO interviewflow_auth_executor',t);
  EXECUTE format('GRANT SELECT,INSERT ON app.%I TO interviewflow_app',t);
 END LOOP;
END $$;
GRANT UPDATE(disposition,updated_at,reference_seen) ON app.practice_targets TO interviewflow_app;
GRANT UPDATE(body,assistance,row_version,job_id,updated_at) ON app.practice_attempts TO interviewflow_app;

CREATE FUNCTION app.practice_has_voice(p_session uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT EXISTS(SELECT 1 FROM app.voice_sessions
  WHERE session_id=p_session AND workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id());
$$;

CREATE FUNCTION app.practice_job_valid(p_job uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT EXISTS(
  SELECT 1 FROM app.coaching_jobs j JOIN app.practice_attempts a ON a.job_id=j.id
  JOIN app.practice_targets t ON t.id=a.target_id
  JOIN app.mock_interview_sessions s ON s.id=t.session_id
  JOIN app.mock_interview_reviews r ON r.session_id=t.session_id AND r.root_id=t.root_id AND r.job_id=t.review_id
  WHERE j.id=p_job AND j.kind='practice_assess' AND j.resource_id=s.id
    AND j.payload->>'attempt_id'=a.id::text AND j.payload->>'rubric_version'=t.rubric_version::text
    AND j.workspace_id=t.workspace_id AND j.owner_user_id=t.owner_user_id
    AND s.deleted_at IS NULL AND s.status='ended' AND s.interaction_mode='text'
    AND NOT EXISTS(SELECT 1 FROM app.voice_sessions WHERE session_id=s.id)
    AND s.epoch::text=j.payload->>'epoch' AND r.result IS NOT NULL AND app.mock_sources_valid(s.id)
 );
$$;

CREATE FUNCTION app.practice_model_input(p_job uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT jsonb_build_object('criterion',j.payload->'criterion','question',q.body,'answer',a.body,
   'baseline',CASE WHEN t.criterion='original' THEN '[]'::jsonb ELSE (
    SELECT COALESCE(jsonb_agg(jsonb_build_object('id',m.id,'role',m.role,'body',m.body)
      ORDER BY m.sequence_no),'[]'::jsonb)
    FROM app.mock_interview_messages m WHERE m.session_id=s.id AND m.root_id=t.root_id
   ) END, 'role',s.role,'job_requirements',left(s.jd,1000))
 FROM app.coaching_jobs j JOIN app.practice_attempts a ON a.job_id=j.id
 JOIN app.practice_targets t ON t.id=a.target_id
 JOIN app.mock_interview_sessions s ON s.id=t.session_id
 JOIN app.mock_interview_messages q ON q.id=t.question_id
 WHERE j.id=p_job AND app.practice_job_valid(j.id);
$$;

CREATE FUNCTION app.practice_publish(p_id uuid,p_lease uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id AND kind='practice_assess' FOR UPDATE;
 IF j.status='succeeded' THEN RETURN true; END IF;
 IF j.id IS NULL OR j.status<>'saved' OR j.lease IS DISTINCT FROM p_lease OR j.lease_until<clock_timestamp() THEN RETURN false; END IF;
 IF NOT app.coaching_valid(j.id) THEN
  UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED' WHERE id=j.id;
  RETURN false;
 END IF;
 UPDATE app.coaching_jobs SET status='succeeded',payload='{}' WHERE id=j.id;
 PERFORM app.mock_event(j.resource_id,'practice_ready',j.id,'{}');
 RETURN true;
END $$;

CREATE FUNCTION app.practice_refresh(p_target uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE t app.practice_targets; available boolean; BEGIN
 SELECT * INTO t FROM app.practice_targets WHERE id=p_target AND owner_user_id=app.request_user_id()
 AND workspace_id=app.request_workspace_id();
 IF t.id IS NULL THEN RETURN false; END IF;
 SELECT EXISTS(SELECT 1 FROM app.mock_interview_reviews r WHERE r.session_id=t.session_id AND r.root_id=t.root_id
   AND r.job_id=t.review_id AND r.result IS NOT NULL AND app.mock_sources_valid(t.session_id)) INTO available;
 IF NOT available THEN
  UPDATE app.coaching_jobs j SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED'
  FROM app.practice_attempts a WHERE a.target_id=t.id AND a.job_id=j.id AND j.kind='practice_assess' AND j.status<>'invalidated';
 ELSE
  UPDATE app.coaching_jobs j SET status=CASE WHEN j.started_at IS NULL THEN 'queued' ELSE 'outcome_unknown' END,
   error_code=CASE WHEN j.started_at IS NULL THEN NULL ELSE 'MODEL_OUTCOME_UNKNOWN' END,lease=NULL,lease_until=NULL
  FROM app.practice_attempts a WHERE a.target_id=t.id AND a.job_id=j.id AND j.kind='practice_assess'
    AND j.status='running' AND j.lease_until<clock_timestamp();
 END IF;
 RETURN available;
END $$;

CREATE FUNCTION app.practice_forget_attempt(p_attempt uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE a app.practice_attempts; BEGIN
 SELECT * INTO a FROM app.practice_attempts WHERE id=p_attempt AND owner_user_id=app.request_user_id()
 AND workspace_id=app.request_workspace_id() FOR UPDATE;
 IF a.id IS NULL THEN RETURN false; END IF;
 UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED'
 WHERE resource_id=(SELECT session_id FROM app.practice_targets WHERE id=a.target_id)
 AND kind='practice_assess' AND owner_user_id=a.owner_user_id AND workspace_id=a.workspace_id
 AND (id=a.job_id OR payload->>'attempt_id'=a.id::text);
 DELETE FROM app.practice_attempts WHERE id=a.id;
 RETURN true;
END $$;

CREATE FUNCTION app.practice_source_removed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
BEGIN
 UPDATE app.coaching_jobs SET status='invalidated',payload='{}',result=NULL,error_code='INPUT_CHANGED'
 WHERE resource_id=NEW.id AND kind='practice_assess';
 RETURN NEW;
END $$;
CREATE TRIGGER practice_source_removed AFTER UPDATE OF deleted_at ON app.mock_interview_sessions
 FOR EACH ROW WHEN (OLD.deleted_at IS DISTINCT FROM NEW.deleted_at AND NEW.deleted_at IS NOT NULL)
 EXECUTE FUNCTION app.practice_source_removed();

DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text AS sig,proname FROM pg_proc WHERE pronamespace='app'::regnamespace
   AND proname IN ('practice_has_voice','practice_job_valid','practice_model_input','practice_publish','practice_refresh','practice_forget_attempt','practice_source_removed') LOOP
  EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor';
  EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC';
  IF f.proname IN ('practice_has_voice','practice_refresh','practice_forget_attempt') THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_app'; END IF;
  IF f.proname='practice_publish' THEN EXECUTE 'GRANT EXECUTE ON FUNCTION '||f.sig||' TO interviewflow_worker'; END IF;
 END LOOP;
END $$;
