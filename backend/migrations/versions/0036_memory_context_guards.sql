CREATE FUNCTION app.memory_source_context(p_id uuid) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE s app.memory_sources;out jsonb; BEGIN
 SELECT * INTO s FROM app.memory_sources WHERE id=p_id;
 IF s.id IS NULL OR NOT app.memory_source_valid(p_id) THEN RETURN '{}'; END IF;
 IF s.source_kind='mock' THEN
  SELECT jsonb_build_object('question',left(q.body,2000),'topic',q.topic,'review_notes',
   CASE WHEN r.result IS NULL THEN NULL ELSE jsonb_build_object('score',r.result->'score','shortcomings',r.result->'shortcomings') END)
  INTO out FROM app.mock_interview_messages u JOIN app.mock_interview_messages q ON q.id=u.parent_id
   LEFT JOIN app.mock_interview_reviews r ON r.session_id=u.session_id AND r.root_id=u.root_id WHERE u.id=s.id;
 ELSIF s.source_kind='study' THEN
  SELECT jsonb_build_object('question',left(v.title,1500),'selected_text',left(t.selected_text,1000)) INTO out
   FROM app.study_messages m JOIN app.study_threads t ON t.id=m.thread_id JOIN app.question_versions v ON v.id=t.question_version_id WHERE m.id=s.id;
 ELSIF s.source_kind='training' THEN
  SELECT jsonb_build_object('question',left(i.prompt_text,2000),'review_notes',
   CASE WHEN e.id IS NULL THEN NULL ELSE jsonb_build_object('score',e.overall_score,'shortcomings',e.shortcomings) END) INTO out
   FROM app.interview_answer_versions v JOIN app.interview_answers a ON a.id=v.answer_id JOIN app.interview_items i ON i.id=a.item_id
   LEFT JOIN app.interview_evaluations e ON e.answer_version_id=v.id WHERE v.id=s.id;
 END IF;
 RETURN COALESCE(out,'{}'); END $$;
ALTER FUNCTION app.memory_source_context(uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.memory_source_context(uuid) FROM PUBLIC;

ALTER TABLE app.mock_interview_sessions ADD CONSTRAINT mock_current_question_owner
 FOREIGN KEY(workspace_id,owner_user_id,id,current_question_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE app.mock_interview_sessions ADD CONSTRAINT mock_current_job_owner
 FOREIGN KEY(workspace_id,owner_user_id,current_job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id);
ALTER TABLE app.mock_interview_messages ADD CONSTRAINT mock_message_job_owner
 FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id);
ALTER TABLE app.mock_interview_drafts ADD CONSTRAINT mock_draft_question_owner
 FOREIGN KEY(workspace_id,owner_user_id,session_id,question_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id);
