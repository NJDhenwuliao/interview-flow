CREATE FUNCTION app.personalization_context(p_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE b app.personalization_bundles; BEGIN
 IF p_id IS NULL THEN RETURN '{}'; END IF;
 SELECT * INTO b FROM app.personalization_bundles WHERE id=p_id;
 PERFORM 1 FROM app.personalization_settings WHERE owner_user_id=b.owner_user_id FOR SHARE;
 IF NOT app.personalization_valid(p_id) THEN RETURN '{}'; END IF;
 RETURN b.context; END $$;

CREATE FUNCTION app.mock_job_valid(p_id uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE j app.coaching_jobs;s app.mock_interview_sessions;b jsonb; BEGIN
 SELECT * INTO j FROM app.coaching_jobs WHERE id=p_id;
 SELECT * INTO s FROM app.mock_interview_sessions WHERE id=j.resource_id AND owner_user_id=j.owner_user_id;
 IF s.id IS NULL OR s.deleted_at IS NOT NULL OR s.status='cancelled' OR s.epoch IS DISTINCT FROM (j.payload->>'epoch')::bigint THEN RETURN false; END IF;
 IF j.kind IN ('mock_prepare','mock_turn') AND (s.status='ended' OR s.current_job_id IS DISTINCT FROM j.id) THEN RETURN false; END IF;
 FOR b IN SELECT value FROM jsonb_array_elements(COALESCE(j.payload->'bank','[]')) LOOP
  IF NOT EXISTS(SELECT 1 FROM app.questions q JOIN app.occurrence_question_links l ON l.question_id=q.id AND l.status='accepted' AND l.valid_to IS NULL
    JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.invalidated_at IS NULL AND o.review_state='approved'
    JOIN app.extraction_jobs x ON x.id=o.extraction_job_id JOIN app.documents d ON d.id=x.document_id
    WHERE q.id=(b->>'id')::uuid AND q.owner_user_id=j.owner_user_id AND q.current_version_id=(b->>'version_id')::uuid
    AND q.status='approved' AND q.deleted_at IS NULL AND x.status='approved' AND d.deleted_at IS NULL
    AND d.current_version_id=x.document_version_id AND d.publication_state<>'withdrawn' AND d.license_state<>'revoked') THEN RETURN false; END IF;
 END LOOP; RETURN true; END $$;

DO $$ DECLARE f record; BEGIN
 FOR f IN SELECT oid::regprocedure::text AS sig FROM pg_proc WHERE pronamespace='app'::regnamespace AND proname IN ('personalization_context','mock_job_valid') LOOP
 EXECUTE 'ALTER FUNCTION '||f.sig||' OWNER TO interviewflow_auth_executor';EXECUTE 'REVOKE ALL ON FUNCTION '||f.sig||' FROM PUBLIC';END LOOP;END $$;
