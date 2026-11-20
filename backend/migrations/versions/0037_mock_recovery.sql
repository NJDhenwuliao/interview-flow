-- No model calls or job replay: expiry only confirms that the old lease is over.
CREATE OR REPLACE FUNCTION app.mock_reconcile(p_session uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.mock_interview_sessions; BEGIN
 SELECT * INTO s FROM app.mock_interview_sessions
 WHERE id=p_session AND owner_user_id=app.request_user_id()
   AND workspace_id=app.request_workspace_id() AND deleted_at IS NULL FOR UPDATE;
 IF s.id IS NULL THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND' USING ERRCODE='42501'; END IF;
 UPDATE app.coaching_jobs SET status=CASE WHEN started_at IS NULL THEN 'queued' ELSE 'outcome_unknown' END,
   error_code=CASE WHEN started_at IS NULL THEN NULL ELSE 'MODEL_OUTCOME_UNKNOWN' END,
   lease=NULL,lease_until=NULL
 WHERE resource_id=s.id AND owner_user_id=s.owner_user_id AND kind LIKE 'mock_%'
   AND status='running' AND lease_until<clock_timestamp();
END $$;
ALTER FUNCTION app.mock_reconcile(uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.mock_reconcile(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mock_reconcile(uuid) TO interviewflow_app;

CREATE OR REPLACE FUNCTION app.coaching_retry_link(p_old uuid,p_new uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE a app.coaching_jobs;b app.coaching_jobs;upgraded boolean; BEGIN
 SELECT * INTO a FROM app.coaching_jobs WHERE id=p_old AND owner_user_id=app.request_user_id();
 SELECT * INTO b FROM app.coaching_jobs WHERE id=p_new AND owner_user_id=app.request_user_id() FOR UPDATE;
 upgraded:=COALESCE((a.payload->>'response_version')::integer,1)<2
   AND b.payload->>'response_version'='2' AND a.kind IN ('mock_prepare','mock_turn','mock_review');
 IF a.id IS NULL OR b.id IS NULL OR a.resource_id IS DISTINCT FROM b.resource_id OR a.kind<>b.kind
   OR a.status NOT IN ('failed','outcome_unknown','invalidated') OR b.status<>'queued' OR b.started_at IS NOT NULL
   OR b.id=a.id OR (a.attempt>=3 AND NOT upgraded) THEN RAISE EXCEPTION 'INVALID_RETRY'; END IF;
 UPDATE app.coaching_jobs SET attempt=CASE WHEN upgraded THEN 1 ELSE a.attempt+1 END WHERE id=b.id;
END $$;
ALTER FUNCTION app.coaching_retry_link(uuid,uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.coaching_retry_link(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.coaching_retry_link(uuid,uuid) TO interviewflow_app;

-- Rebinding a failed review needs a narrow mutation, not general review-table UPDATE.
CREATE OR REPLACE FUNCTION app.mock_review_rebind(p_session uuid,p_root uuid,p_old uuid,p_new uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.mock_interview_sessions;a app.coaching_jobs;b app.coaching_jobs; BEGIN
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=p_session AND owner_user_id=app.request_user_id()
   AND workspace_id=app.request_workspace_id() AND status='ended' AND deleted_at IS NULL FOR UPDATE;
 SELECT * INTO a FROM app.coaching_jobs WHERE id=p_old AND owner_user_id=s.owner_user_id;
 SELECT * INTO b FROM app.coaching_jobs WHERE id=p_new AND owner_user_id=s.owner_user_id;
 IF s.id IS NULL OR a.id IS NULL OR b.id IS NULL OR a.id=b.id
   OR a.resource_id IS DISTINCT FROM s.id OR b.resource_id IS DISTINCT FROM s.id
   OR a.kind<>'mock_review' OR b.kind<>'mock_review' OR a.status NOT IN ('failed','outcome_unknown','invalidated')
   OR b.status<>'queued' OR b.started_at IS NOT NULL OR b.payload->>'root_id' IS DISTINCT FROM p_root::text
   OR NOT app.coaching_valid(b.id) THEN RAISE EXCEPTION 'INVALID_REVIEW_RETRY' USING ERRCODE='42501'; END IF;
 UPDATE app.mock_interview_reviews SET job_id=b.id,result=NULL
   WHERE session_id=s.id AND root_id=p_root AND job_id=a.id AND result IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'REVIEW_STATE_CHANGED' USING ERRCODE='40001'; END IF;
 UPDATE app.mock_interview_sessions SET report_status='running' WHERE id=s.id;
END $$;
ALTER FUNCTION app.mock_review_rebind(uuid,uuid,uuid,uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.mock_review_rebind(uuid,uuid,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mock_review_rebind(uuid,uuid,uuid,uuid) TO interviewflow_app;

-- New automatic reports use the same version as explicit API-created retries.
DO $$ DECLARE definition text; BEGIN
 SELECT pg_get_functiondef('app.mock_reports_enqueue(uuid)'::regprocedure) INTO definition;
 IF strpos(definition,'''response_version'',2')=0 THEN
   IF strpos(definition,'''epoch'',s.epoch,''root_id'',r.id')=0 THEN RAISE EXCEPTION 'Unexpected mock report enqueue function'; END IF;
   EXECUTE replace(definition,'''epoch'',s.epoch,''root_id'',r.id','''response_version'',2,''epoch'',s.epoch,''root_id'',r.id');
 END IF;
END $$;
