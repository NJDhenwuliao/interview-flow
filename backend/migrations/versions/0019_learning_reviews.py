"""Private learning facts and atomic review cycles, without additional workers."""
from alembic import op

revision = "0019_learning_reviews"
down_revision = "0018_interview_agent"
branch_labels = None
depends_on = None

OWNER = "workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()"
IDENTITY = """id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
 owner_user_id uuid NOT NULL REFERENCES app.app_users(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,id), UNIQUE(workspace_id,owner_user_id,id)"""
QUESTION = """question_workspace_id uuid NOT NULL,question_id uuid NOT NULL,
 question_version_id uuid NOT NULL,
 CHECK(question_workspace_id=workspace_id),
 FOREIGN KEY(question_workspace_id,question_id,question_version_id)
 REFERENCES app.question_versions(workspace_id,question_id,id)"""
MUTABLE = """updated_at timestamptz NOT NULL DEFAULT now(),row_version bigint NOT NULL DEFAULT 1 CHECK(row_version>0)"""


def function(signature, body, public=False):
    op.execute(body)
    op.execute(f"ALTER FUNCTION app.{signature} OWNER TO interviewflow_auth_executor")
    op.execute(f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC")
    if public:
        op.execute(f"GRANT EXECUTE ON FUNCTION app.{signature} TO interviewflow_app")


def upgrade():
    op.execute("GRANT CREATE ON SCHEMA app TO interviewflow_auth_executor")
    op.execute("""ALTER TABLE app.workspaces ADD learning_revision bigint NOT NULL DEFAULT 1,
      ADD next_learning_event_seq bigint NOT NULL DEFAULT 1""")
    op.execute("GRANT UPDATE(learning_revision,next_learning_event_seq) ON app.workspaces TO interviewflow_auth_executor")
    op.execute("""ALTER TABLE app.user_question_states ADD self_assessment_question_version_id uuid,
      ADD FOREIGN KEY(question_workspace_id,question_id,self_assessment_question_version_id)
      REFERENCES app.question_versions(workspace_id,question_id,id)""")
    op.execute("""ALTER TABLE app.learning_notes ADD question_version_id uuid,
      ADD note_kind text NOT NULL DEFAULT 'question' CHECK(note_kind IN ('question','answer')),
      ADD UNIQUE(workspace_id,owner_user_id,id),
      ADD FOREIGN KEY(question_workspace_id,question_id,question_version_id)
      REFERENCES app.question_versions(workspace_id,question_id,id)""")
    op.execute("UPDATE app.learning_notes SET note_kind='answer' WHERE answer_version_id IS NOT NULL")
    # Existing history is ordered deterministically without inventing a past version.
    op.execute("""ALTER TABLE app.study_events ADD question_version_id uuid,ADD event_sequence bigint,
      ADD review_task_id uuid,ADD review_attempt_id uuid,ADD note_id uuid,
      ADD UNIQUE(workspace_id,owner_user_id,id),
      ADD FOREIGN KEY(question_workspace_id,question_id,question_version_id)
      REFERENCES app.question_versions(workspace_id,question_id,id),
      ADD FOREIGN KEY(workspace_id,owner_user_id,note_id)
      REFERENCES app.learning_notes(workspace_id,owner_user_id,id)""")
    op.execute("""WITH ranked AS (SELECT id,row_number() OVER
      (PARTITION BY workspace_id ORDER BY received_at,id) AS seq FROM app.study_events)
      UPDATE app.study_events e SET event_sequence=r.seq FROM ranked r WHERE r.id=e.id""")
    op.execute("""UPDATE app.workspaces w SET next_learning_event_seq=
      COALESCE((SELECT max(event_sequence)+1 FROM app.study_events WHERE workspace_id=w.id),1)""")
    op.execute("""ALTER TABLE app.study_events ALTER event_sequence SET NOT NULL,
      ADD UNIQUE(workspace_id,event_sequence)""")
    op.execute("""DO $$ DECLARE x record; BEGIN
      FOR x IN SELECT conname FROM pg_constraint WHERE conrelid='app.study_events'::regclass
        AND contype='c' AND pg_get_constraintdef(oid) LIKE '%event_kind%'
        AND pg_get_constraintdef(oid) NOT LIKE '%recall_grade%'
      LOOP EXECUTE format('ALTER TABLE app.study_events DROP CONSTRAINT %I',x.conname); END LOOP;
      END $$""")
    op.execute("""ALTER TABLE app.study_events ADD CHECK(event_kind IN
      ('favorite_added','favorite_removed','self_assessment_changed','review_completed',
       'review_added','review_rescheduled','review_paused','review_resumed','review_cancelled',
       'review_rebased','review_configured','review_source_unlinked','note_created','note_updated',
       'note_deleted','question_merged'))""")
    op.execute(f"""CREATE TABLE app.review_tasks ({IDENTITY},{QUESTION},{MUTABLE},
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','paused','completed','cancelled')),
      due_at timestamptz NOT NULL,completed_at timestamptz,cancelled_at timestamptz,
      scheduler_version text NOT NULL DEFAULT 'review_rule_v1' CHECK(scheduler_version='review_rule_v1'),
      independent_streak integer NOT NULL DEFAULT 0 CHECK(independent_streak BETWEEN 0 AND 5),
      interval_days integer NOT NULL DEFAULT 0 CHECK(interval_days IN (0,1,3,7,14,30)),
      auto_continue boolean NOT NULL DEFAULT true,
      origin text NOT NULL DEFAULT 'manual' CHECK(origin IN ('manual','interview_recommendation','spaced_review')),
      source_study_event_id uuid,completed_event_id uuid,parent_task_id uuid,
      schedule_reason text NOT NULL,timezone_snapshot text NOT NULL,scheduled_local_date date NOT NULL,
      UNIQUE(workspace_id,owner_user_id,question_id,id),
      UNIQUE(workspace_id,owner_user_id,parent_task_id),
      FOREIGN KEY(workspace_id,owner_user_id,parent_task_id)
        REFERENCES app.review_tasks(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,source_study_event_id)
        REFERENCES app.study_events(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,completed_event_id)
        REFERENCES app.study_events(workspace_id,owner_user_id,id) DEFERRABLE INITIALLY DEFERRED,
      CHECK((status='completed')=(completed_at IS NOT NULL AND completed_event_id IS NOT NULL)),
      CHECK((status='cancelled')=(cancelled_at IS NOT NULL)))""")
    op.execute("""CREATE UNIQUE INDEX one_active_review ON app.review_tasks
      (workspace_id,owner_user_id,question_id) WHERE status IN ('pending','paused')""")
    op.execute("CREATE INDEX review_due ON app.review_tasks(workspace_id,owner_user_id,status,due_at,id)")
    op.execute(f"""CREATE TABLE app.review_attempts ({IDENTITY},{QUESTION},{MUTABLE},
      review_task_id uuid NOT NULL,task_row_version bigint NOT NULL,
      answer_workspace_id uuid,answer_version_id uuid,answer_revealed_at timestamptz,
      status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','completed','abandoned')),
      expires_at timestamptz NOT NULL DEFAULT now()+interval '24 hours',
      started_at timestamptz NOT NULL DEFAULT now(),completed_event_id uuid,
      UNIQUE(workspace_id,owner_user_id,question_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,question_id,review_task_id)
        REFERENCES app.review_tasks(workspace_id,owner_user_id,question_id,id),
      FOREIGN KEY(answer_workspace_id,question_workspace_id,question_id,answer_version_id)
        REFERENCES app.answer_versions(workspace_id,question_workspace_id,question_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,completed_event_id)
        REFERENCES app.study_events(workspace_id,owner_user_id,id) DEFERRABLE INITIALLY DEFERRED,
      CHECK((answer_workspace_id IS NULL)=(answer_version_id IS NULL)),
      CHECK((status='completed')=(completed_event_id IS NOT NULL)))""")
    op.execute("""CREATE UNIQUE INDEX one_active_attempt ON app.review_attempts(review_task_id)
      WHERE status='active'""")
    op.execute("""ALTER TABLE app.study_events
      ADD FOREIGN KEY(workspace_id,owner_user_id,question_id,review_task_id)
        REFERENCES app.review_tasks(workspace_id,owner_user_id,question_id,id),
      ADD FOREIGN KEY(workspace_id,owner_user_id,question_id,review_attempt_id)
        REFERENCES app.review_attempts(workspace_id,owner_user_id,question_id,id)""")
    op.execute(f"""CREATE TABLE app.learning_commands ({IDENTITY},
      operation text NOT NULL,request_key uuid NOT NULL,payload_hash text NOT NULL CHECK(payload_hash ~ '^[0-9a-f]{{64}}$'),
      question_workspace_id uuid NOT NULL,question_id uuid NOT NULL,
      note_id uuid,review_task_id uuid,review_attempt_id uuid,primary_event_id uuid,
      UNIQUE(workspace_id,owner_user_id,request_key),
      FOREIGN KEY(question_workspace_id,question_id) REFERENCES app.questions(workspace_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,note_id) REFERENCES app.learning_notes(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,review_task_id) REFERENCES app.review_tasks(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,review_attempt_id) REFERENCES app.review_attempts(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,owner_user_id,primary_event_id) REFERENCES app.study_events(workspace_id,owner_user_id,id),
      CHECK(question_workspace_id=workspace_id),
      CHECK(operation IN ('state','note_create','note_update','note_delete','review_add',
        'reschedule','pause','resume','configure','cancel','rebase','start','reveal','complete',
        'remove_note','remove_review','remove_state')))""")
    op.execute(f"""CREATE TABLE app.learning_interview_links ({IDENTITY},
      review_task_id uuid NOT NULL,session_id uuid NOT NULL,item_id uuid NOT NULL,assessment_id uuid,
      FOREIGN KEY(workspace_id,owner_user_id,review_task_id) REFERENCES app.review_tasks(workspace_id,owner_user_id,id),
      FOREIGN KEY(workspace_id,session_id) REFERENCES app.interview_sessions(workspace_id,id),
      FOREIGN KEY(workspace_id,session_id,item_id) REFERENCES app.interview_items(workspace_id,session_id,id),
      FOREIGN KEY(workspace_id,session_id,assessment_id) REFERENCES app.interview_assessments(workspace_id,session_id,id),
      UNIQUE NULLS NOT DISTINCT(review_task_id,item_id,assessment_id))""")
    tables = ("user_question_states","study_events","learning_notes","review_tasks","review_attempts",
              "learning_commands","learning_interview_links")
    for name in tables:
        op.execute(f"ALTER TABLE app.{name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE app.{name} FORCE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON app.{name} FROM interviewflow_app,interviewflow_worker")
        op.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON app.{name} TO interviewflow_auth_executor")
        op.execute(f"CREATE POLICY learning_executor ON app.{name} TO interviewflow_auth_executor USING(true) WITH CHECK(true)")
        op.execute(f"GRANT SELECT ON app.{name} TO interviewflow_app")
    for name in ("review_tasks","review_attempts"):
        op.execute(f"CREATE TRIGGER bump_version BEFORE UPDATE ON app.{name} FOR EACH ROW EXECUTE FUNCTION app.bump_row_version()")
    function("learning_question_visible(uuid)", """CREATE FUNCTION app.learning_question_visible(p_q uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.questions q WHERE q.id=p_q AND q.workspace_id=app.request_workspace_id()
        AND q.owner_user_id=app.request_user_id() AND app.library_question_visible(q.id)) $$""", True)
    function("learning_answer_valid(uuid,uuid,uuid)", """CREATE FUNCTION app.learning_answer_valid(p_a uuid,p_q uuid,p_v uuid)
      RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
      SELECT EXISTS(SELECT 1 FROM app.answer_versions v JOIN app.answer_sets s ON s.id=v.answer_set_id
        WHERE v.id=p_a AND v.workspace_id=app.request_workspace_id() AND v.question_id=p_q
        AND v.question_version_id=p_v AND s.current_version_id=v.id AND v.review_state='approved'
        AND app.answer_visible(v.id) AND NOT EXISTS(SELECT 1 FROM app.answer_job_sources js
          JOIN app.documents d ON d.id=js.document_id WHERE js.job_id=v.generation_job_id
            AND d.current_version_id<>js.document_version_id)) $$""", True)
    for name in ("user_question_states","study_events","review_tasks","review_attempts"):
        op.execute(f"""CREATE POLICY learning_read ON app.{name} FOR SELECT TO interviewflow_app
          USING({OWNER} AND app.learning_question_visible(question_id))""")
    op.execute(f"""CREATE POLICY learning_read ON app.learning_notes FOR SELECT TO interviewflow_app
      USING({OWNER} AND deleted_at IS NULL AND app.learning_question_visible(question_id)
        AND (answer_version_id IS NULL OR app.answer_visible(answer_version_id)))""")
    op.execute(f"CREATE POLICY learning_read ON app.learning_commands FOR SELECT TO interviewflow_app USING({OWNER})")
    op.execute(f"""CREATE POLICY learning_read ON app.learning_interview_links FOR SELECT TO interviewflow_app
      USING({OWNER} AND app.interview_item_visible(item_id) AND
        (assessment_id IS NULL OR EXISTS(SELECT 1 FROM app.interview_assessments a
          WHERE a.id=assessment_id AND app.interview_feedback_visible(a.evaluation_id))))""")
    function("learning_event(uuid,text,uuid,uuid,uuid,uuid,text,boolean,jsonb)",
             EVENT)
    function("learning_write(text,uuid,jsonb,uuid,text)", WRITE, True)
    function("learning_unavailable()", UNAVAILABLE, True)
    function("learning_link(uuid,uuid,uuid)", LINK, True)
    function("learning_merge_preview(uuid,uuid)", MERGE_PREVIEW, True)
    function("learning_merge(uuid,uuid,bigint,boolean)", MERGE, True)
    # Unlink in the tombstone transaction; covers all deletion callers and cleanup.
    function("learning_unlink_interview()", UNLINK)
    op.execute("""CREATE TRIGGER learning_unlink BEFORE UPDATE OF deleted_at ON app.interview_sessions
      FOR EACH ROW WHEN (OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL)
      EXECUTE FUNCTION app.learning_unlink_interview()""")
    op.execute("REVOKE CREATE ON SCHEMA app FROM interviewflow_auth_executor")


EVENT = """CREATE FUNCTION app.learning_event(p_q uuid,p_kind text,p_version uuid,p_task uuid,
 p_attempt uuid,p_note uuid,p_grade text,p_hint boolean,p_details jsonb) RETURNS uuid
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE e uuid:=gen_random_uuid(); seq bigint; w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id();
 BEGIN
 IF u IS NULL OR octet_length(p_details::text)>4096 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
 UPDATE app.workspaces SET next_learning_event_seq=next_learning_event_seq+1,
   learning_revision=learning_revision+1 WHERE id=w RETURNING next_learning_event_seq-1 INTO seq;
 INSERT INTO app.study_events(id,workspace_id,owner_user_id,question_workspace_id,question_id,
   question_version_id,event_kind,event_sequence,review_task_id,review_attempt_id,note_id,
   recall_grade,used_hint,occurred_at,client_event_id,details)
 VALUES(e,w,u,w,p_q,p_version,p_kind,seq,p_task,p_attempt,p_note,p_grade,p_hint,now(),e::text,p_details);
 RETURN e; END $$"""

WRITE = """CREATE FUNCTION app.learning_write(p_op text,p_id uuid,p jsonb,p_key uuid,p_hash text)
 RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id(); q uuid; v uuid;
   old app.learning_commands; n app.learning_notes; t app.review_tasks; a app.review_attempts;
   st app.user_question_states; result_id uuid; event_id uuid; next_id uuid; av uuid;
   tz text; due timestamptz; today date; streak integer; days integer; count_answers integer;
   receipt jsonb; grade text; hint boolean; removed boolean:=p_op LIKE 'remove_%';
 BEGIN
 IF u IS NULL OR p_key IS NULL OR p_hash !~ '^[0-9a-f]{64}$' OR jsonb_typeof(p)<>'object'
   THEN RAISE EXCEPTION 'AUTH_REQUIRED'; END IF;
 PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
 SELECT timezone INTO tz FROM app.app_users WHERE id=u;
 today:=(now() AT TIME ZONE tz)::date;
 SELECT * INTO old FROM app.learning_commands WHERE workspace_id=w AND owner_user_id=u AND request_key=p_key;
 IF FOUND THEN
   IF old.operation<>p_op OR old.payload_hash<>p_hash THEN RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT'; END IF;
   IF NOT removed AND NOT app.learning_question_visible(old.question_id)
      THEN RAISE EXCEPTION 'QUESTION_UNAVAILABLE'; END IF;
   RETURN to_jsonb(old)-'payload_hash'-'owner_user_id'-'workspace_id';
 END IF;
 IF p_op IN ('state','review_add','note_create','remove_state') THEN
   q:=p_id;
 ELSIF p_op IN ('note_update','note_delete','remove_note') THEN
   SELECT * INTO n FROM app.learning_notes WHERE id=p_id AND workspace_id=w AND owner_user_id=u FOR UPDATE;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF; q:=n.question_id;
 ELSIF p_op IN ('reveal','complete') THEN
   SELECT * INTO a FROM app.review_attempts WHERE id=p_id AND workspace_id=w AND owner_user_id=u;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF;
   SELECT * INTO t FROM app.review_tasks WHERE id=a.review_task_id FOR UPDATE;
   SELECT * INTO a FROM app.review_attempts WHERE id=p_id FOR UPDATE; q:=a.question_id;
 ELSE
   SELECT * INTO t FROM app.review_tasks WHERE id=p_id AND workspace_id=w AND owner_user_id=u FOR UPDATE;
   IF NOT FOUND THEN RAISE EXCEPTION 'RESOURCE_NOT_FOUND'; END IF; q:=t.question_id;
 END IF;
 IF NOT removed AND NOT app.learning_question_visible(q) THEN RAISE EXCEPTION 'QUESTION_UNAVAILABLE'; END IF;
 SELECT current_version_id INTO v FROM app.questions WHERE id=q;
 IF p_op IN ('state','review_add','note_create') AND v IS DISTINCT FROM (p->>'question_version_id')::uuid
   THEN RAISE EXCEPTION 'REVIEW_CONTEXT_CHANGED'; END IF;
 IF p_op IN ('review_add','reschedule','resume','rebase') THEN
   IF p->>'date' IS NULL THEN due:=now();
   ELSE
     IF (p->>'date')::date<=today OR (p->>'date')::date>today+365 THEN RAISE EXCEPTION 'INVALID_DATE'; END IF;
     due:=((p->>'date')::date+time '09:00') AT TIME ZONE tz;
   END IF;
 END IF;
 IF p_op IN ('state','remove_state') THEN
   SELECT * INTO st FROM app.user_question_states WHERE workspace_id=w AND owner_user_id=u AND question_id=q FOR UPDATE;
   IF COALESCE(st.row_version,0) IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF removed THEN
     UPDATE app.user_question_states SET is_favorite=false,self_assessment='unstudied',
       self_assessment_question_version_id=NULL,last_answer_workspace_id=NULL,last_answer_version_id=NULL
       WHERE workspace_id=w AND owner_user_id=u AND question_id=q;
     event_id:=app.learning_event(q,'self_assessment_changed',NULL,NULL,NULL,NULL,NULL,NULL,'{}');
   ELSE
     INSERT INTO app.user_question_states(workspace_id,owner_user_id,question_workspace_id,question_id)
       VALUES(w,u,w,q) ON CONFLICT DO NOTHING;
     IF p->>'is_favorite' IS NOT NULL AND (p->>'is_favorite')::boolean IS DISTINCT FROM COALESCE(st.is_favorite,false) THEN
       UPDATE app.user_question_states SET is_favorite=(p->>'is_favorite')::boolean WHERE workspace_id=w AND owner_user_id=u AND question_id=q;
       event_id:=app.learning_event(q,CASE WHEN (p->>'is_favorite')::boolean THEN 'favorite_added' ELSE 'favorite_removed' END,v,NULL,NULL,NULL,NULL,NULL,'{}');
     END IF;
     IF p->>'self_assessment' IS NOT NULL AND (p->>'self_assessment' IS DISTINCT FROM st.self_assessment OR
       v IS DISTINCT FROM st.self_assessment_question_version_id) THEN
       UPDATE app.user_question_states SET self_assessment=p->>'self_assessment',self_assessment_question_version_id=v
         WHERE workspace_id=w AND owner_user_id=u AND question_id=q;
       event_id:=app.learning_event(q,'self_assessment_changed',v,NULL,NULL,NULL,NULL,NULL,
         jsonb_build_object('self_assessment',p->>'self_assessment'));
     END IF;
   END IF;
 ELSIF p_op='note_create' THEN
   IF length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   IF (SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND deleted_at IS NULL)>=2000 OR
     (SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND question_id=q AND deleted_at IS NULL)>=50
     THEN RAISE EXCEPTION 'NOTE_LIMIT'; END IF;
   av:=(p->>'answer_version_id')::uuid;
   IF av IS NOT NULL AND NOT app.learning_answer_valid(av,q,v) THEN RAISE EXCEPTION 'ANSWER_UNAVAILABLE'; END IF;
   INSERT INTO app.learning_notes(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
     body_markdown,answer_workspace_id,answer_version_id,note_kind)
   VALUES(w,u,w,q,v,p->>'body',CASE WHEN av IS NOT NULL THEN w END,av,
     CASE WHEN av IS NULL THEN 'question' ELSE 'answer' END) RETURNING id INTO result_id;
   event_id:=app.learning_event(q,'note_created',v,NULL,NULL,result_id,NULL,NULL,'{}');
 ELSIF p_op IN ('note_update','note_delete','remove_note') THEN
   IF n.deleted_at IS NOT NULL THEN RAISE EXCEPTION 'RESOURCE_GONE'; END IF;
   IF n.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF p_op='note_update' THEN
     IF n.answer_version_id IS NOT NULL AND NOT app.answer_visible(n.answer_version_id) AND
       NOT COALESCE((p->>'convert_to_question')::boolean,false) THEN RAISE EXCEPTION 'ANSWER_UNAVAILABLE'; END IF;
     IF length(btrim(p->>'body')) NOT BETWEEN 1 AND 8000 THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
     UPDATE app.learning_notes SET body_markdown=p->>'body',
       answer_workspace_id=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE answer_workspace_id END,
       answer_version_id=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE answer_version_id END,
       answer_section_id=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE answer_section_id END,
       selected_text=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE selected_text END,
       selection_start=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE selection_start END,
       selection_end=CASE WHEN (p->>'convert_to_question')::boolean THEN NULL ELSE selection_end END,
       note_kind=CASE WHEN (p->>'convert_to_question')::boolean THEN 'question' ELSE note_kind END WHERE id=n.id;
   ELSE
     UPDATE app.learning_notes SET body_markdown='',selected_text=NULL,selection_start=NULL,selection_end=NULL,
       deleted_at=now() WHERE id=n.id;
   END IF;
   result_id:=n.id;
   event_id:=app.learning_event(q,CASE WHEN p_op='note_update' THEN 'note_updated' ELSE 'note_deleted' END,
     n.question_version_id,NULL,NULL,n.id,NULL,NULL,'{}');
 ELSIF p_op='review_add' THEN
   SELECT * INTO t FROM app.review_tasks WHERE workspace_id=w AND owner_user_id=u AND question_id=q
     AND status IN ('pending','paused') FOR UPDATE;
   IF NOT FOUND THEN
     INSERT INTO app.review_tasks(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
       due_at,auto_continue,schedule_reason,timezone_snapshot,scheduled_local_date)
     VALUES(w,u,w,q,v,due,COALESCE((p->>'auto_continue')::boolean,true),'manual',tz,(due AT TIME ZONE tz)::date)
       RETURNING * INTO t;
     event_id:=app.learning_event(q,'review_added',v,t.id,NULL,NULL,NULL,NULL,'{}');
   END IF;
 ELSIF p_op IN ('reschedule','pause','resume','configure','cancel','rebase','remove_review') THEN
   IF t.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF t.status NOT IN ('pending','paused') THEN RAISE EXCEPTION 'REVIEW_NOT_ACTIVE'; END IF;
   IF p_op='rebase' AND (p->>'question_version_id')::uuid IS DISTINCT FROM v THEN RAISE EXCEPTION 'REVIEW_CONTEXT_CHANGED'; END IF;
   IF p_op='configure' AND p->>'auto_continue' IS NULL THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
   UPDATE app.review_tasks SET
     status=CASE WHEN p_op='pause' THEN 'paused' WHEN p_op='resume' THEN 'pending'
       WHEN p_op IN ('cancel','remove_review') THEN 'cancelled' ELSE status END,
     cancelled_at=CASE WHEN p_op IN ('cancel','remove_review') THEN now() ELSE NULL END,
     due_at=COALESCE(due,due_at),timezone_snapshot=CASE WHEN due IS NULL THEN timezone_snapshot ELSE tz END,
     scheduled_local_date=CASE WHEN due IS NULL THEN scheduled_local_date ELSE (due AT TIME ZONE tz)::date END,
     question_version_id=CASE WHEN p_op='rebase' THEN v ELSE question_version_id END,
     independent_streak=CASE WHEN p_op='rebase' THEN 0 ELSE independent_streak END,
     auto_continue=COALESCE((p->>'auto_continue')::boolean,auto_continue),
     schedule_reason=CASE WHEN due IS NULL THEN schedule_reason ELSE 'manual' END WHERE id=t.id;
   UPDATE app.review_attempts SET status='abandoned' WHERE review_task_id=t.id AND status='active';
   event_id:=app.learning_event(q,CASE p_op WHEN 'pause' THEN 'review_paused' WHEN 'resume' THEN 'review_resumed'
     WHEN 'cancel' THEN 'review_cancelled' WHEN 'remove_review' THEN 'review_cancelled'
     WHEN 'rebase' THEN 'review_rebased' WHEN 'configure' THEN 'review_configured' ELSE 'review_rescheduled' END,
     v,t.id,NULL,NULL,NULL,NULL,jsonb_build_object('old_due_at',t.due_at,'due_at',due));
 ELSIF p_op='start' THEN
   IF t.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF t.status<>'pending' THEN RAISE EXCEPTION 'REVIEW_NOT_ACTIVE'; END IF;
   IF t.question_version_id<>v THEN RAISE EXCEPTION 'REVIEW_CONTEXT_CHANGED'; END IF;
   SELECT * INTO a FROM app.review_attempts WHERE review_task_id=t.id AND status='active';
   IF FOUND AND a.expires_at>now() AND a.task_row_version=t.row_version AND
     NOT COALESCE((p->>'restart')::boolean,false) THEN result_id:=a.id;
   ELSE
     UPDATE app.review_attempts SET status='abandoned' WHERE review_task_id=t.id AND status='active';
     av:=(p->>'answer_version_id')::uuid;
     IF av IS NULL THEN
       SELECT count(*),(array_agg(id))[1] INTO count_answers,av FROM app.answer_versions
         WHERE question_id=q AND app.learning_answer_valid(id,q,v);
       IF count_answers>1 THEN RAISE EXCEPTION 'ANSWER_SELECTION_REQUIRED'; END IF;
     ELSIF NOT app.learning_answer_valid(av,q,v) THEN RAISE EXCEPTION 'ANSWER_UNAVAILABLE';
     END IF;
     INSERT INTO app.review_attempts(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
       review_task_id,task_row_version,answer_workspace_id,answer_version_id)
     VALUES(w,u,w,q,v,t.id,t.row_version,CASE WHEN av IS NOT NULL THEN w END,av) RETURNING id INTO result_id;
   END IF;
 ELSIF p_op IN ('reveal','complete') THEN
   IF a.row_version IS DISTINCT FROM (p->>'row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
   IF a.status<>'active' OR t.status<>'pending' THEN RAISE EXCEPTION 'REVIEW_NOT_ACTIVE'; END IF;
   IF a.expires_at<=now() THEN RAISE EXCEPTION 'REVIEW_EXPIRED'; END IF;
   IF a.task_row_version<>t.row_version OR a.question_version_id<>v THEN RAISE EXCEPTION 'REVIEW_CONTEXT_CHANGED'; END IF;
   IF p_op='reveal' THEN
     IF a.answer_version_id IS NULL OR NOT app.answer_visible(a.answer_version_id) THEN RAISE EXCEPTION 'ANSWER_UNAVAILABLE'; END IF;
     UPDATE app.review_attempts SET answer_revealed_at=COALESCE(answer_revealed_at,now()) WHERE id=a.id;
   ELSE
     IF t.row_version IS DISTINCT FROM (p->>'task_row_version')::bigint THEN RAISE EXCEPTION 'VERSION_CONFLICT'; END IF;
     IF (a.answer_version_id IS NULL OR NOT app.answer_visible(a.answer_version_id)) AND
       NOT COALESCE((p->>'allow_without_reference')::boolean,false) THEN RAISE EXCEPTION 'ANSWER_UNAVAILABLE'; END IF;
     grade:=p->>'recall_grade'; hint:=(p->>'used_hint')::boolean;
     IF grade NOT IN ('not_recalled','partial','independent') OR grade IS NULL OR NOT p ? 'used_hint'
       THEN RAISE EXCEPTION 'INVALID_INPUT'; END IF;
     streak:=CASE WHEN grade='independent' AND hint IS FALSE THEN LEAST(t.independent_streak+1,5) ELSE 0 END;
     days:=(ARRAY[1,3,7,14,30])[GREATEST(streak,1)];
     event_id:=app.learning_event(q,'review_completed',v,t.id,a.id,NULL,grade,hint,
       jsonb_build_object('scheduler_version','review_rule_v1','independent_streak',streak,'interval_days',days,
         'reference_shown',a.answer_revealed_at IS NOT NULL,'reference_available',
         a.answer_version_id IS NOT NULL AND app.answer_visible(a.answer_version_id)));
     UPDATE app.review_tasks SET status='completed',completed_at=now(),completed_event_id=event_id WHERE id=t.id;
     UPDATE app.review_attempts SET status='completed',completed_event_id=event_id WHERE id=a.id;
     INSERT INTO app.user_question_states(workspace_id,owner_user_id,question_workspace_id,question_id)
       VALUES(w,u,w,q) ON CONFLICT DO NOTHING;
     UPDATE app.user_question_states SET last_studied_at=now(),
       last_answer_version_id=CASE WHEN app.answer_visible(a.answer_version_id) THEN a.answer_version_id END,
       last_answer_workspace_id=CASE WHEN app.answer_visible(a.answer_version_id) THEN w END
       WHERE workspace_id=w AND owner_user_id=u AND question_id=q;
     IF p->>'self_assessment' IS NOT NULL THEN
       UPDATE app.user_question_states SET self_assessment=p->>'self_assessment',self_assessment_question_version_id=v
         WHERE workspace_id=w AND owner_user_id=u AND question_id=q;
       PERFORM app.learning_event(q,'self_assessment_changed',v,t.id,NULL,NULL,NULL,NULL,
         jsonb_build_object('self_assessment',p->>'self_assessment'));
     END IF;
     IF t.auto_continue THEN
       due:=((today+days)+time '09:00') AT TIME ZONE tz;
       INSERT INTO app.review_tasks(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
         due_at,independent_streak,interval_days,auto_continue,origin,source_study_event_id,parent_task_id,
         schedule_reason,timezone_snapshot,scheduled_local_date)
       VALUES(w,u,w,q,v,due,streak,days,true,'spaced_review',event_id,t.id,
         CASE WHEN streak>0 THEN 'independent' ELSE 'repeat' END,tz,today+days) RETURNING id INTO next_id;
       INSERT INTO app.learning_interview_links(workspace_id,owner_user_id,review_task_id,session_id,item_id,assessment_id)
         SELECT w,u,next_id,l.session_id,l.item_id,l.assessment_id FROM app.learning_interview_links l
         WHERE l.review_task_id=t.id AND app.interview_item_visible(l.item_id) AND (l.assessment_id IS NULL OR
           EXISTS(SELECT 1 FROM app.interview_assessments x WHERE x.id=l.assessment_id
             AND app.interview_feedback_visible(x.evaluation_id)));
     END IF;
   END IF;
   result_id:=a.id;
 ELSE RAISE EXCEPTION 'INVALID_OPERATION';
 END IF;
 INSERT INTO app.learning_commands(workspace_id,owner_user_id,operation,request_key,payload_hash,
   question_workspace_id,question_id,note_id,review_task_id,review_attempt_id,primary_event_id)
 VALUES(w,u,p_op,p_key,p_hash,w,q,CASE WHEN p_op LIKE 'note_%' OR p_op='remove_note' THEN result_id END,
   t.id,CASE WHEN p_op IN ('start','reveal','complete') THEN result_id END,event_id)
 RETURNING to_jsonb(learning_commands)-'payload_hash'-'owner_user_id'-'workspace_id' INTO receipt;
 RETURN receipt;
 END $$"""

UNAVAILABLE = """CREATE FUNCTION app.learning_unavailable() RETURNS jsonb
 LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 SELECT COALESCE(jsonb_agg(x),'[]') FROM (
 SELECT 'note' AS kind,id,row_version,'关联不可用' AS reason FROM app.learning_notes
 WHERE workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id() AND deleted_at IS NULL
 AND (NOT app.learning_question_visible(question_id) OR
   (answer_version_id IS NOT NULL AND NOT app.answer_visible(answer_version_id)))
 UNION ALL SELECT 'review',id,row_version,'题目来源不可用' FROM app.review_tasks
 WHERE workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()
 AND status IN ('pending','paused') AND NOT app.learning_question_visible(question_id)
 UNION ALL SELECT 'state',question_id,row_version,'题目来源不可用' FROM app.user_question_states
 WHERE workspace_id=app.request_workspace_id() AND owner_user_id=app.request_user_id()
 AND (is_favorite OR self_assessment<>'unstudied') AND NOT app.learning_question_visible(question_id)
 LIMIT 100) x $$"""

LINK = """CREATE FUNCTION app.learning_link(p_task uuid,p_item uuid,p_assessment uuid) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE t app.review_tasks; i app.interview_items; s app.interview_sessions; w uuid:=app.request_workspace_id();
 BEGIN
 PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
 SELECT * INTO t FROM app.review_tasks WHERE id=p_task AND workspace_id=w AND owner_user_id=app.request_user_id();
 SELECT * INTO i FROM app.interview_items WHERE id=p_item;
 SELECT * INTO s FROM app.interview_sessions WHERE id=i.session_id FOR UPDATE;
 IF t.id IS NULL OR s.status<>'completed' OR s.deleted_at IS NOT NULL OR s.owner_user_id<>app.request_user_id()
   OR i.question_id<>t.question_id OR i.question_version_id<>t.question_version_id OR NOT app.interview_item_visible(i.id)
   OR (p_assessment IS NOT NULL AND NOT EXISTS(SELECT 1 FROM app.interview_assessments x
     JOIN app.interview_evaluations e ON e.id=x.evaluation_id WHERE x.id=p_assessment
       AND e.item_id=i.id AND app.interview_feedback_visible(e.id))) THEN RAISE EXCEPTION 'INTERVIEW_SOURCE_UNAVAILABLE'; END IF;
 IF EXISTS(SELECT 1 FROM app.learning_interview_links WHERE review_task_id=p_task AND item_id=p_item
   AND assessment_id IS NOT DISTINCT FROM p_assessment) THEN RETURN; END IF;
 IF (SELECT count(*) FROM app.learning_interview_links WHERE review_task_id=p_task)>=10 THEN RAISE EXCEPTION 'SOURCE_LIMIT'; END IF;
 INSERT INTO app.learning_interview_links(workspace_id,owner_user_id,review_task_id,session_id,item_id,assessment_id)
 VALUES(w,app.request_user_id(),p_task,s.id,i.id,p_assessment);
 UPDATE app.workspaces SET learning_revision=learning_revision+1 WHERE id=w;
 END $$"""

UNLINK = """CREATE FUNCTION app.learning_unlink_interview() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE x record; seq bigint;
 BEGIN
 FOR x IN SELECT DISTINCT review_task_id FROM app.learning_interview_links WHERE session_id=OLD.id LOOP
   UPDATE app.workspaces SET next_learning_event_seq=next_learning_event_seq+1,learning_revision=learning_revision+1
     WHERE id=OLD.workspace_id RETURNING next_learning_event_seq-1 INTO seq;
   INSERT INTO app.study_events(workspace_id,owner_user_id,question_workspace_id,question_id,
     question_version_id,event_kind,event_sequence,review_task_id,occurred_at,client_event_id,details)
   SELECT workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
     'review_source_unlinked',seq,id,now(),gen_random_uuid()::text,jsonb_build_object('session_id',OLD.id)
     FROM app.review_tasks WHERE id=x.review_task_id;
 END LOOP;
 DELETE FROM app.learning_interview_links WHERE session_id=OLD.id;
 RETURN NEW; END $$"""

MERGE_PREVIEW = """CREATE FUNCTION app.learning_merge_preview(p_target uuid,p_source uuid) RETURNS jsonb
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE result jsonb; w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id();
 BEGIN
 PERFORM 1 FROM app.workspaces WHERE id=w FOR UPDATE;
 IF NOT app.learning_question_visible(p_target) OR NOT app.learning_question_visible(p_source)
   THEN RAISE EXCEPTION 'QUESTION_UNAVAILABLE'; END IF;
 SELECT jsonb_build_object('learning_revision',learning_revision,
   'favorite_count',(SELECT count(*) FROM app.user_question_states WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source) AND is_favorite),
   'note_count',(SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source) AND deleted_at IS NULL),
   'answer_note_count',(SELECT count(*) FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND question_id=p_source AND deleted_at IS NULL AND answer_version_id IS NOT NULL),
   'active_reviews',(SELECT count(*) FROM app.review_tasks WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source) AND status IN ('pending','paused')),
   'has_learning',EXISTS(SELECT 1 FROM app.user_question_states WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source))
     OR EXISTS(SELECT 1 FROM app.learning_notes WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source))
     OR EXISTS(SELECT 1 FROM app.study_events WHERE workspace_id=w AND owner_user_id=u AND question_id IN (p_target,p_source)))
 INTO result FROM app.workspaces WHERE id=w;
 RETURN result; END $$"""

MERGE = """CREATE FUNCTION app.learning_merge(p_target uuid,p_source uuid,p_revision bigint,p_allow boolean) RETURNS void
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,app AS $$
 DECLARE info jsonb; w uuid:=app.request_workspace_id(); u uuid:=app.request_user_id();
   source app.review_tasks; target app.review_tasks; v uuid;
 BEGIN
 info:=app.learning_merge_preview(p_target,p_source);
 IF (info->>'has_learning')::boolean AND p_revision IS DISTINCT FROM (info->>'learning_revision')::bigint
   THEN RAISE EXCEPTION 'MERGE_LEARNING_CONTEXT_CHANGED'; END IF;
 IF (info->>'answer_note_count')::integer>0 AND NOT p_allow THEN RAISE EXCEPTION 'MERGE_LEARNING_CONFIRMATION_REQUIRED'; END IF;
 IF NOT (info->>'has_learning')::boolean THEN RETURN; END IF;
 SELECT current_version_id INTO v FROM app.questions WHERE id=p_target;
 INSERT INTO app.user_question_states(workspace_id,owner_user_id,question_workspace_id,question_id,is_favorite)
 SELECT w,u,w,p_target,is_favorite FROM app.user_question_states WHERE workspace_id=w AND owner_user_id=u AND question_id=p_source
 ON CONFLICT(workspace_id,owner_user_id,question_workspace_id,question_id) DO UPDATE
 SET is_favorite=user_question_states.is_favorite OR EXCLUDED.is_favorite;
 UPDATE app.learning_notes SET question_id=p_target,question_version_id=NULL
   WHERE workspace_id=w AND owner_user_id=u AND question_id=p_source AND deleted_at IS NULL AND answer_version_id IS NULL;
 SELECT * INTO source FROM app.review_tasks WHERE workspace_id=w AND owner_user_id=u AND question_id=p_source AND status IN ('pending','paused');
 SELECT * INTO target FROM app.review_tasks WHERE workspace_id=w AND owner_user_id=u AND question_id=p_target AND status IN ('pending','paused');
 IF source.id IS NOT NULL THEN
   UPDATE app.review_tasks SET status='cancelled',cancelled_at=now() WHERE id=source.id;
   IF target.id IS NULL THEN
     INSERT INTO app.review_tasks(workspace_id,owner_user_id,question_workspace_id,question_id,question_version_id,
       due_at,status,auto_continue,schedule_reason,timezone_snapshot,scheduled_local_date)
     VALUES(w,u,w,p_target,v,source.due_at,source.status,source.auto_continue,'merge',source.timezone_snapshot,source.scheduled_local_date);
   ELSIF source.status='pending' AND target.status='pending' THEN
     UPDATE app.review_tasks SET due_at=LEAST(source.due_at,target.due_at),independent_streak=0,schedule_reason='merge'
       WHERE id=target.id;
   END IF;
 END IF;
 UPDATE app.review_attempts SET status='abandoned' WHERE workspace_id=w AND owner_user_id=u
   AND question_id IN (p_source,p_target) AND status='active';
 PERFORM app.learning_event(p_source,'question_merged',NULL,source.id,NULL,NULL,NULL,NULL,jsonb_build_object('target_question_id',p_target));
 END $$"""


def downgrade():
    raise RuntimeError("Destructive downgrade disabled; use a reviewed forward migration.")
