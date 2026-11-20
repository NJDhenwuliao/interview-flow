CREATE FUNCTION app.mock_sources_valid(p_id uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT EXISTS(SELECT 1 FROM app.mock_interview_sessions WHERE id=p_id AND deleted_at IS NULL)
 AND NOT EXISTS(SELECT 1 FROM app.mock_interview_messages m CROSS JOIN LATERAL jsonb_array_elements(m.sources) b
 WHERE m.session_id=p_id AND NOT EXISTS(
  SELECT 1 FROM app.questions q JOIN app.occurrence_question_links l ON l.question_id=q.id AND l.question_workspace_id=q.workspace_id
   AND l.status='accepted' AND l.valid_to IS NULL
  JOIN app.question_occurrences o ON o.id=l.occurrence_id AND o.invalidated_at IS NULL AND o.review_state='approved'
  JOIN app.extraction_jobs x ON x.id=o.extraction_job_id AND x.status='approved'
  JOIN app.documents d ON d.id=x.document_id AND d.deleted_at IS NULL AND d.current_version_id=x.document_version_id
   AND d.publication_state<>'withdrawn' AND d.license_state<>'revoked'
  WHERE q.id=(b->>'id')::uuid AND q.owner_user_id=m.owner_user_id AND q.current_version_id=(b->>'version_id')::uuid
    AND q.deleted_at IS NULL AND q.status='approved')) $$;
ALTER FUNCTION app.mock_sources_valid(uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.mock_sources_valid(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mock_sources_valid(uuid) TO interviewflow_app;

ALTER TABLE app.mock_interview_messages ADD CONSTRAINT mock_parent_owner
 FOREIGN KEY(workspace_id,owner_user_id,session_id,parent_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE app.mock_interview_messages ADD CONSTRAINT mock_root_owner
 FOREIGN KEY(workspace_id,owner_user_id,session_id,root_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE app.mock_interview_reviews ADD CONSTRAINT mock_review_root_owner
 FOREIGN KEY(workspace_id,owner_user_id,session_id,root_id) REFERENCES app.mock_interview_messages(workspace_id,owner_user_id,session_id,id);
ALTER TABLE app.mock_interview_reviews ADD CONSTRAINT mock_review_job_owner
 FOREIGN KEY(workspace_id,owner_user_id,job_id) REFERENCES app.coaching_jobs(workspace_id,owner_user_id,id);

CREATE FUNCTION app.memory_source_removed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
DECLARE u uuid; parent uuid; BEGIN
 IF TG_TABLE_NAME='study_threads' THEN
  IF NEW.status<>'deleted' THEN RETURN NEW; END IF;
 ELSIF TG_TABLE_NAME IN ('mock_interview_sessions','interview_sessions') THEN
  IF NEW.deleted_at IS NULL THEN RETURN NEW; END IF;
 END IF;
 u:=NEW.owner_user_id;parent:=NEW.id;
 DELETE FROM app.memory_evidence WHERE source_id IN(SELECT id FROM app.memory_sources WHERE owner_user_id=u AND parent_id=parent);
 UPDATE app.memory_sources SET body='' WHERE owner_user_id=u AND parent_id=parent;
 UPDATE app.memory_items SET state='inactive',row_version=row_version+1 WHERE owner_user_id=u AND origin='automatic'
  AND state='active' AND NOT EXISTS(SELECT 1 FROM app.memory_evidence WHERE item_id=memory_items.id);
 UPDATE app.personalization_bundles SET context='{}',revoked=true WHERE owner_user_id=u;
 UPDATE app.personalization_settings SET revocation_epoch=revocation_epoch+1,revision=revision+1 WHERE owner_user_id=u;
 UPDATE app.coaching_jobs SET payload='{}',result=NULL,status='invalidated' WHERE owner_user_id=u AND kind='memory' AND status IN ('queued','running','saved');
 RETURN NEW; END $$;
ALTER FUNCTION app.memory_source_removed() OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.memory_source_removed() FROM PUBLIC;
CREATE TRIGGER memory_study_removed AFTER UPDATE OF status ON app.study_threads FOR EACH ROW WHEN(OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION app.memory_source_removed();
CREATE TRIGGER memory_training_removed AFTER UPDATE OF deleted_at ON app.interview_sessions FOR EACH ROW WHEN(OLD.deleted_at IS DISTINCT FROM NEW.deleted_at) EXECUTE FUNCTION app.memory_source_removed();
CREATE TRIGGER memory_mock_removed AFTER UPDATE OF deleted_at ON app.mock_interview_sessions FOR EACH ROW WHEN(OLD.deleted_at IS DISTINCT FROM NEW.deleted_at) EXECUTE FUNCTION app.memory_source_removed();

CREATE FUNCTION app.coaching_release_saved(p_id uuid,p_lease uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 UPDATE app.coaching_jobs SET lease=NULL,lease_until=NULL WHERE id=p_id AND lease=p_lease AND status='saved';
END $$;
CREATE FUNCTION app.mock_resume_saved(p_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$ BEGIN
 UPDATE app.coaching_jobs j SET not_before=clock_timestamp() FROM app.mock_interview_sessions s
 WHERE s.id=p_id AND s.owner_user_id=app.request_user_id() AND s.current_job_id=j.id AND j.status='saved';
END $$;
ALTER FUNCTION app.coaching_release_saved(uuid,uuid) OWNER TO interviewflow_auth_executor;
ALTER FUNCTION app.mock_resume_saved(uuid) OWNER TO interviewflow_auth_executor;
REVOKE ALL ON FUNCTION app.coaching_release_saved(uuid,uuid),app.mock_resume_saved(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.coaching_release_saved(uuid,uuid) TO interviewflow_worker;
GRANT EXECUTE ON FUNCTION app.mock_resume_saved(uuid) TO interviewflow_app;
