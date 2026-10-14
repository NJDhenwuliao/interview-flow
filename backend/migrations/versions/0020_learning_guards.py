"""Forward hardening after 0019: bounded commands, source validation and time rules."""
from importlib import import_module
from alembic import op

revision = "0020_learning_guards"
down_revision = "0019_learning_reviews"
branch_labels = None
depends_on = None


def upgrade():
    base = import_module("backend.migrations.versions.0019_learning_reviews")
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    base.function("learning_due(date,text)", """CREATE FUNCTION app.learning_due(p_day date,p_zone text)
      RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE local_time timestamp:=p_day+time '09:00'; instant timestamptz; i integer;
      BEGIN
      FOR i IN 0..1440 LOOP
        instant:=local_time AT TIME ZONE p_zone;
        IF instant AT TIME ZONE p_zone=local_time THEN RETURN instant; END IF;
        local_time:=local_time+interval '1 minute';
      END LOOP;
      RAISE EXCEPTION 'INVALID_DATE'; END $$""")
    body = base.WRITE.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    body = body.replace("today:=(now() AT TIME ZONE tz)::date;", """today:=(now() AT TIME ZONE tz)::date;
 IF p_op NOT IN ('state','review_add','note_create','note_update','note_delete','remove_note',
   'remove_state','remove_review','reschedule','pause','resume','configure','cancel','rebase','start','reveal','complete')
   OR p_id IS NULL OR p_hash IS NULL THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
 IF p_op IN ('state','note_update','note_delete','remove_note','remove_state','remove_review',
   'reschedule','pause','resume','configure','cancel','rebase','start','reveal','complete')
   AND (p->>'row_version' IS NULL OR (p->>'row_version')::bigint<0)
   THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
 IF p_op IN ('state','note_create','review_add') AND p->>'question_version_id' IS NULL
   THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;""")
    body = body.replace("length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000",
                        "(p->>'body' IS NULL OR length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000)")
    body = body.replace("((p->>'date')::date+time '09:00') AT TIME ZONE tz",
                        "app.learning_due((p->>'date')::date,tz)")
    body = body.replace("((today+days)+time '09:00') AT TIME ZONE tz", "app.learning_due(today+days,tz)")
    # Store the actual scheduling day in its timezone, including a forward adjustment.
    body = body.replace("END,tz,today+days)", "END,tz,(due AT TIME ZONE tz)::date)")
    base.function("learning_write(text,uuid,jsonb,uuid,text)", body, True)
    link = base.LINK.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    link = link.replace("IF t.id IS NULL OR s.status", """IF app.request_user_id() IS NULL OR t.id IS NULL OR i.id IS NULL OR s.id IS NULL
   OR i.workspace_id<>w OR s.workspace_id<>w OR t.status NOT IN ('pending','paused') OR s.status""")
    base.function("learning_link(uuid,uuid,uuid)", link, True)
    op.execute("""ALTER TABLE app.interview_sessions ADD UNIQUE(workspace_id,owner_user_id,id);
      ALTER TABLE app.learning_commands ADD interview_session_id uuid,
        ADD FOREIGN KEY(workspace_id,owner_user_id,interview_session_id)
        REFERENCES app.interview_sessions(workspace_id,owner_user_id,id)""")
    op.execute("""DO $$ DECLARE x record; BEGIN
      FOR x IN SELECT conname FROM pg_constraint WHERE conrelid='app.learning_commands'::regclass
        AND contype='c' AND pg_get_constraintdef(oid) LIKE '%operation%'
      LOOP EXECUTE format('ALTER TABLE app.learning_commands DROP CONSTRAINT %I',x.conname); END LOOP;
      END $$""")
    op.execute("""ALTER TABLE app.learning_commands ADD CHECK(operation IN
      ('state','note_create','note_update','note_delete','review_add','reschedule','pause','resume','configure',
       'cancel','rebase','start','reveal','complete','remove_note','remove_review','remove_state','interview_reviews'))""")
    base.function("learning_record_batch(uuid,uuid,uuid,text)", """CREATE FUNCTION app.learning_record_batch(
      p_session uuid,p_task uuid,p_key uuid,p_hash text) RETURNS void
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      DECLARE t app.review_tasks; w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id();
      BEGIN
      PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
      SELECT * INTO t FROM app.review_tasks WHERE id=p_task AND workspace_id=w AND owner_user_id=u;
      IF u IS NULL OR t.id IS NULL OR p_key IS NULL OR p_hash IS NULL OR p_hash !~ '^[0-9a-f]{64}$'
        OR NOT EXISTS(SELECT 1 FROM app.interview_sessions WHERE id=p_session AND workspace_id=w
          AND owner_user_id=u AND status='completed' AND deleted_at IS NULL)
        THEN RAISE EXCEPTION 'INTERVIEW_SOURCE_UNAVAILABLE'; END IF;
      INSERT INTO app.learning_commands(workspace_id,owner_user_id,operation,request_key,payload_hash,
        question_workspace_id,question_id,review_task_id,interview_session_id)
      VALUES(w,u,'interview_reviews',p_key,p_hash,w,t.question_id,t.id,p_session);
      END $$""",True)
    op.execute("""ALTER TABLE app.learning_commands ADD CHECK(
      (operation='interview_reviews')=(interview_session_id IS NOT NULL))""")
    base.function("learning_mark_interview_origin(uuid)", """CREATE FUNCTION app.learning_mark_interview_origin(p_task uuid)
      RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      BEGIN
      PERFORM 1 FROM app.workspaces WHERE id=app.request_workspace_id() FOR UPDATE;
      UPDATE app.review_tasks t SET origin='interview_recommendation'
        WHERE t.id=p_task AND t.workspace_id=app.request_workspace_id() AND t.owner_user_id=app.request_user_id()
          AND t.origin='manual' AND t.status IN ('pending','paused') AND EXISTS(
            SELECT 1 FROM app.learning_interview_links l WHERE l.review_task_id=t.id AND app.interview_item_visible(l.item_id));
      END $$""",True)
    # Executor bypasses ordinary policies internally; every function must explicitly
    # constrain input IDs, not rely on NULL-valued predicates falling into rejection.
    op.execute("""ALTER TABLE app.study_events ADD CONSTRAINT bounded_learning_details
      CHECK(octet_length(details::text)<=4096) NOT VALID""")
    op.execute("ALTER TABLE app.study_events VALIDATE CONSTRAINT bounded_learning_details")
    op.execute("""ALTER TABLE app.review_tasks ADD CONSTRAINT complete_review_metadata
      CHECK((status='completed' AND completed_at IS NOT NULL AND completed_event_id IS NOT NULL)
        OR (status<>'completed' AND completed_at IS NULL AND completed_event_id IS NULL))""")
    op.execute("""ALTER TABLE app.learning_interview_links ADD CONSTRAINT learning_source_owner_guard
      CHECK(workspace_id IS NOT NULL AND owner_user_id IS NOT NULL)""")
    # Active cycles share a canonical question; preserve that relation in parent FKs.
    op.execute("""ALTER TABLE app.review_tasks ADD CONSTRAINT learning_parent_question
      FOREIGN KEY(workspace_id,owner_user_id,question_id,parent_task_id)
      REFERENCES app.review_tasks(workspace_id,owner_user_id,question_id,id)""")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")


def downgrade():
    raise RuntimeError("Destructive downgrade disabled; use a reviewed forward migration.")
