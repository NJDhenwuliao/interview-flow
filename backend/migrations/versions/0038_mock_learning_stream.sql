CREATE FUNCTION app.mock_learning_progress(p_id uuid,p_lease uuid,p_text text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.mock_interview_sessions; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=j.resource_id;
 IF j.id IS NULL OR s.id IS NULL OR j.kind<>'mock_explain' OR j.status<>'running' OR j.lease IS DISTINCT FROM p_lease
   OR j.lease_until<clock_timestamp() OR s.deleted_at IS NOT NULL OR s.status<>'ended'
   OR s.epoch IS DISTINCT FROM (j.payload->>'epoch')::bigint OR NOT app.coaching_valid(j.id) THEN RETURN false; END IF;
 IF p_text IS NULL OR length(p_text)>14000 THEN RETURN false; END IF;
 PERFORM app.mock_event(s.id,'learning_progress',j.id,jsonb_build_object('text',p_text));
 RETURN true;
END $$;
ALTER FUNCTION app.mock_learning_progress(uuid,uuid,text) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.mock_learning_progress(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mock_learning_progress(uuid,uuid,text) TO interviewflow_worker;
