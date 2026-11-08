"""Rollback-only real PostgreSQL learning, privacy and workflow tests."""
import os
import unittest
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.tests import test_extraction_database as fixture
from backend.tests.test_extraction import RESULT
from backend.modules.extraction.schemas import ReviewInput, ExtractionResult
from backend.modules.library.schemas import LibraryFilter, QuestionEdit, MergeInput
from backend.modules.learning.schemas import StateInput, NoteCreate, NoteUpdate, VersionInput, ReviewCreate, ReviewStart, ReviewComplete, ReviewAction, InterviewReviews
from backend.modules.learning.service import LearningService
from backend.modules.library.service import LibraryService
from backend.modules.interviews.schemas import ScopePreview, InterviewScope
from backend.modules.interviews.service import InterviewService
from backend.core.errors import ApiError
from backend.modules.sources.schemas import SourceCreate
from backend.tests.test_extraction import SOURCE
from backend.tests import test_answers_database as answer_fixture
from backend.tests import test_interview_database as interview_fixture
from backend.modules.answers.schemas import AnswerAction
from backend.modules.learning.scheduler import schedule, next_interval


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST")=="1","Opt-in isolated PostgreSQL")
class LearningDatabaseTests(unittest.TestCase):
    setUp = fixture.ExtractionDatabaseTests.setUp
    create = fixture.ExtractionDatabaseTests.create
    worker = fixture.ExtractionDatabaseTests.worker
    finish = fixture.ExtractionDatabaseTests.finish
    ready = fixture.ExtractionDatabaseTests.ready

    def setup_learning(self):
        job=self.ready()
        self.jobs.review(self.ta,job["id"],ReviewInput(row_version=job["row_version"],action="approve",result=ExtractionResult.model_validate(RESULT)))
        self.library=LibraryService(self.db)
        self.learning=LearningService(self.db)
        self.q=self.library.list(self.ta,LibraryFilter())["items"][0]
        self.qid=self.q["id"]; self.qv=self.q["question_version_id"]

    def write(self, op, rid, payload, key=None):
        return self.learning.write(self.ta,op,rid,payload,key or uuid4())

    def add(self):
        return self.write("review_add",self.qid,ReviewCreate(question_id=self.qid,question_version_id=self.qv))["review"]

    def test_favorite_noop_notes_cas_and_cross_user(self):
        self.setup_learning()
        p=StateInput(row_version=0,question_version_id=self.qv,is_favorite=True)
        key=uuid4(); result=self.write("state",self.qid,p,key)
        self.assertTrue(result["state"]["is_favorite"])
        selection=self.learning.selection(self.ta,LibraryFilter(),'favorites','due')
        self.assertEqual([str(q) for q in selection['ids']],[str(self.qid)])
        self.assertEqual(self.learning.selection(self.tb,LibraryFilter(),'favorites','due')['ids'],[])
        self.assertEqual(self.write("state",self.qid,p,key)["state"],result["state"])
        with self.assertRaises(ApiError): self.learning.state(self.tb,self.qid)
        self.assertEqual(self.learning.questions(self.tb,LibraryFilter())["items"],[])
        before=len(self.learning.events(self.ta)["items"])
        self.write("state",self.qid,StateInput(row_version=result["state"]["row_version"],question_version_id=self.qv,is_favorite=True))
        self.assertEqual(len(self.learning.events(self.ta)["items"]),before)
        note=self.write("note_create",self.qid,NoteCreate(question_id=self.qid,question_version_id=self.qv,body="my note"))["note"]
        with self.assertRaises(ApiError):
            self.learning.write(self.tb,"note_update",note["id"],NoteUpdate(row_version=note["row_version"],body="stolen"),uuid4())
        updated=self.write("note_update",note["id"],NoteUpdate(row_version=note["row_version"],body="updated"))["note"]
        with self.assertRaises(ApiError): self.write("note_update",note["id"],NoteUpdate(row_version=note["row_version"],body="old"))
        removed=self.write("note_delete",note["id"],VersionInput(row_version=updated["row_version"]))
        self.assertIsNone(removed["note"])
        self.assertEqual(self.c.scalar(text("SELECT body_markdown FROM app.learning_notes WHERE id=:id"),{"id":note["id"]}),"")

    def test_review_cycle_idempotency_and_old_attempt(self):
        self.setup_learning()
        t=self.add(); self.assertEqual(self.add()["id"],t["id"])
        a=self.write("start",t["id"],ReviewStart(row_version=t["row_version"]))["attempt"]
        self.assertNotIn("answer",a)
        p=ReviewComplete(row_version=a["row_version"],task_row_version=t["row_version"],
            recall_grade="independent",used_hint=False,allow_without_reference=True)
        key=uuid4()
        r=self.write("complete",a["id"],p,key)
        self.assertEqual(r["attempt"]["next_review"]["independent_streak"],1)
        self.assertEqual(r["attempt"]["next_review"]["interval_days"],1)
        self.assertEqual(self.write("complete",a["id"],p,key)["attempt"]["next_review"]["id"],r["attempt"]["next_review"]["id"])
        with self.assertRaises(ApiError): self.write("complete",a["id"],p)
        overview=self.learning.overview(self.ta,LibraryFilter())
        self.assertEqual(overview["completed_today"],1)
        self.assertEqual(overview["completed_questions_today"],1)
        self.assertEqual(len([e for e in self.learning.events(self.ta)["items"] if e["event_kind"]=="review_completed"]),1)

    def test_reschedule_rebase_and_source_withdrawal(self):
        self.setup_learning()
        t=self.add(); a=self.write("start",t["id"],ReviewStart(row_version=t["row_version"]))["attempt"]
        t=self.write("pause",t["id"],ReviewAction(row_version=t["row_version"]))["review"]
        self.assertEqual(self.learning.attempt(self.ta,a["id"])["status"],"abandoned")
        t=self.write("resume",t["id"],ReviewAction(row_version=t["row_version"]))["review"]
        new=self.library.edit(self.ta,self.qid,QuestionEdit(row_version=self.q["row_version"],title="Changed question",
            question_kind=self.q["question_kind"],topic_labels=[],reason="test"),uuid4())
        self.assertEqual(len(self.learning.reviews(self.ta,LibraryFilter(),"blocked")["items"]),1)
        with self.assertRaises(ApiError): self.write("start",t["id"],ReviewStart(row_version=t["row_version"]))
        t=self.write("rebase",t["id"],ReviewAction(row_version=t["row_version"],question_version_id=new["question_version_id"]))["review"]
        self.assertEqual(t["question_version_id"],new["question_version_id"])
        self.sources.remove(self.ta,self.source["id"],self.source["row_version"])
        self.assertEqual(self.learning.reviews(self.ta,LibraryFilter(),"due")["items"],[])
        unavailable=self.learning.unavailable(self.ta)["items"]
        self.assertEqual(unavailable[0]["kind"],"review")
        self.assertNotIn("title",unavailable[0])
        self.write("remove_review",t["id"],VersionInput(row_version=t["row_version"]))
        self.assertEqual(self.learning.unavailable(self.ta)["items"],[])

    def test_immutable_events_and_no_worker_grants(self):
        self.setup_learning(); self.add()
        with self.db.authenticated(self.ta) as (c,_):
            for sql in ("UPDATE app.study_events SET details='{}'","DELETE FROM app.learning_commands","INSERT INTO app.review_tasks DEFAULT VALUES"):
                with self.assertRaises(DBAPIError):
                    with c.begin_nested(): c.execute(text(sql))
        with self.assertRaises(DBAPIError): self.worker("SELECT count(*) FROM app.review_tasks")

    def test_multiple_question_scope_never_expands(self):
        self.setup_learning()
        service=InterviewService(self.db)
        result=service.preview(self.ta,ScopePreview(scope=InterviewScope(question_ids=[self.qid],include_demo=True)))
        self.assertEqual(result["candidate_count"],1)
        result=service.preview(self.ta,ScopePreview(scope=InterviewScope(question_ids=[self.qid])))
        self.assertEqual(result["candidate_count"],0)
        with self.assertRaises(ApiError):
            service.preview(self.tb,ScopePreview(scope=InterviewScope(question_ids=[self.qid],include_demo=True)))

    def test_database_rule_matches_python_and_unknown_hint(self):
        self.setup_learning()
        t=self.add()
        for grade,hint in (("independent",False),("independent",False),("independent",None),("partial",False)):
            previous=t["independent_streak"]
            a=self.write("start",t["id"],ReviewStart(row_version=t["row_version"]))["attempt"]
            result=self.write("complete",a["id"],ReviewComplete(row_version=a["row_version"],task_row_version=t["row_version"],
                recall_grade=grade,used_hint=hint,allow_without_reference=True))
            t=result["attempt"]["next_review"]
            streak,days=next_interval(previous,grade,hint)
            self.assertEqual((t["independent_streak"],t["interval_days"]),(streak,days))
            self.assertEqual(t["due_at"],schedule(self.c.scalar(text("SELECT now()")),"Asia/Shanghai",interval=days))
        t=self.write("configure",t["id"],ReviewAction(row_version=t["row_version"],auto_continue=False))["review"]
        a=self.write("start",t["id"],ReviewStart(row_version=t["row_version"]))["attempt"]
        r=self.write("complete",a["id"],ReviewComplete(row_version=a["row_version"],task_row_version=t["row_version"],
            recall_grade="not_recalled",used_hint=True,allow_without_reference=True))
        self.assertIsNone(r["attempt"]["next_review"])
        self.assertEqual(r["state"]["self_assessment"],"unstudied")

    def test_merge_learning_preview_revision_and_pause(self):
        self.setup_learning()
        target=self.q
        target_task=self.add()
        self.write("pause",target_task["id"],ReviewAction(row_version=target_task["row_version"]))
        self.source=self.sources.create(self.ta,SourceCreate(title="second",raw_text=SOURCE+" extra",is_demo=True,authorization_ack=True),uuid4())
        j=self.ready()
        self.jobs.review(self.ta,j["id"],ReviewInput(row_version=j["row_version"],action="approve",result=ExtractionResult.model_validate(RESULT)))
        source=self.library.duplicates(self.ta,target["id"])["items"][0]
        self.write("state",source["id"],StateInput(row_version=0,question_version_id=source["question_version_id"],is_favorite=True,self_assessment="basic_mastery"))
        note=self.write("note_create",source["id"],NoteCreate(question_id=source["id"],question_version_id=source["question_version_id"],body="general note"))["note"]
        self.write("review_add",source["id"],ReviewCreate(question_id=source["id"],question_version_id=source["question_version_id"]))
        info=self.library.merge_learning_preview(self.ta,target["id"],source["id"])
        with self.assertRaises(ApiError):
            self.library.merge(self.ta,target["id"],MergeInput(row_version=target["row_version"],
                source_question_id=source["id"],source_row_version=source["row_version"],reason="test"),uuid4())
        self.library.merge(self.ta,target["id"],MergeInput(row_version=target["row_version"],
            source_question_id=source["id"],source_row_version=source["row_version"],reason="test",
            learning_revision=info["learning_revision"]),uuid4())
        target_state=self.learning.state(self.ta,target["id"])
        self.assertTrue(target_state["is_favorite"])
        self.assertEqual(target_state["self_assessment"],"unstudied")
        self.assertEqual(target_state["review"]["status"],"paused")
        self.assertEqual(str(self.learning.note(self.ta,note["id"])["question_id"]),str(target["id"]))
        self.assertIsNone(self.learning.note(self.ta,note["id"])["question_version_id"])
        # A merged source is hidden to the API; administrator inspection verifies
        # that historical facts were retained instead of rewritten to the target.
        self.assertEqual(self.c.scalar(text("SELECT question_id FROM app.study_events WHERE note_id=:n AND event_kind='note_created'"),{"n":note["id"]}),source["id"])

    def test_note_lists_filters_and_date_queries(self):
        self.setup_learning()
        self.write("note_create",self.qid,NoteCreate(question_id=self.qid,question_version_id=self.qv,body="private"))
        self.assertEqual(len(self.learning.notes(self.ta,LibraryFilter(),self.qid)["items"]),1)
        self.assertEqual(self.learning.notes(self.tb,LibraryFilter())["items"],[])
        self.assertEqual(self.learning.notes(self.ta,LibraryFilter(search="impossible"))["items"],[])
        self.assertEqual(self.learning.reviews(self.ta,LibraryFilter(),"today")["items"],[])
        from datetime import timedelta
        now=self.c.scalar(text("SELECT now()"))
        future=(now.date()+timedelta(days=2))
        r=self.write("review_add",self.qid,ReviewCreate(question_id=self.qid,question_version_id=self.qv,date=future))
        self.assertEqual(len(self.learning.reviews(self.ta,LibraryFilter(),"future")["items"]),1)
        self.assertGreater(r["review"]["due_at"],now)


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST")=="1","Opt-in isolated PostgreSQL")
class LearningAnswerTests(unittest.TestCase):
    setUp = answer_fixture.AnswerDatabaseTests.setUp
    published = answer_fixture.AnswerDatabaseTests.published
    create = answer_fixture.AnswerDatabaseTests.create
    worker = answer_fixture.AnswerDatabaseTests.worker
    finish = answer_fixture.AnswerDatabaseTests.finish
    ready = answer_fixture.AnswerDatabaseTests.ready
    task = answer_fixture.AnswerDatabaseTests.task
    generated = answer_fixture.AnswerDatabaseTests.generated

    def prepare_learning(self):
        _,answer=self.generated()
        self.answers.action(self.ta,answer["id"],AnswerAction(row_version=answer["row_version"]))
        self.learning=LearningService(self.db)
        self.qv=self.library.detail(self.ta,self.qid)["question_version_id"]
        return self.answers.detail(self.ta,answer["id"])

    def test_folded_answer_reveal_withdrawal_and_user_notes(self):
        answer=self.prepare_learning()
        t=self.learning.write(self.ta,"review_add",self.qid,ReviewCreate(question_id=self.qid,question_version_id=self.qv),uuid4())["review"]
        a=self.learning.write(self.ta,"start",t["id"],ReviewStart(row_version=t["row_version"]),uuid4())["attempt"]
        self.assertEqual(a["answer_version_id"],answer["id"])
        self.assertNotIn("sections",a)
        note=self.learning.write(self.ta,"note_create",self.qid,
            NoteCreate(question_id=self.qid,question_version_id=self.qv,answer_version_id=answer["id"],body="own note"),uuid4())["note"]
        r=self.learning.reveal(self.ta,a["id"],VersionInput(row_version=a["row_version"]),uuid4())
        self.assertTrue(r["answer"]["sections"])
        a=r["attempt"]
        self.answers.action(self.ta,answer["id"],AnswerAction(row_version=answer["row_version"]),withdraw=True)
        self.assertFalse(self.learning.attempt(self.ta,a["id"])["reference_available"])
        self.assertEqual(self.learning.notes(self.ta,LibraryFilter())["items"],[])
        self.assertNotIn("body",self.learning.unavailable(self.ta)["items"][0])
        p=ReviewComplete(row_version=a["row_version"],task_row_version=t["row_version"],recall_grade="independent",used_hint=False)
        with self.assertRaises(ApiError):self.learning.write(self.ta,"complete",a["id"],p,uuid4())
        r=self.learning.write(self.ta,"complete",a["id"],p.model_copy(update={"allow_without_reference":True}),uuid4())
        self.assertFalse(r["attempt"]["result"]["details"]["reference_available"])
        self.learning.write(self.ta,"remove_note",note["id"],VersionInput(row_version=note["row_version"]),uuid4())
        self.assertEqual(self.c.scalar(text("SELECT body_markdown FROM app.learning_notes WHERE id=:id"),{"id":note["id"]}),"")

    def test_multiple_adopted_answer_sets_require_selection(self):
        answer=self.prepare_learning()
        # The current generator uses one general set. Model a second legitimate
        # context in a synthetic fixture to verify future multi-set behavior.
        self.c.execute(text("UPDATE app.answer_sets SET context_key='alternative-test' WHERE id=:id"),
                       {"id":answer["answer_set_id"]})
        _,other=self.generated()
        self.answers.action(self.ta,other["id"],AnswerAction(row_version=other["row_version"]))
        t=self.learning.write(self.ta,"review_add",self.qid,ReviewCreate(question_id=self.qid,question_version_id=self.qv),uuid4())["review"]
        with self.assertRaises(ApiError) as e:
            self.learning.write(self.ta,"start",t["id"],ReviewStart(row_version=t["row_version"]),uuid4())
        self.assertEqual(e.exception.code,"ANSWER_SELECTION_REQUIRED")
        a=self.learning.write(self.ta,"start",t["id"],ReviewStart(row_version=t["row_version"],answer_version_id=answer["id"]),uuid4())["attempt"]
        self.assertEqual(a["answer_version_id"],answer["id"])


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST")=="1","Opt-in isolated PostgreSQL")
class LearningInterviewTests(unittest.TestCase):
    setUp = fixture.ExtractionDatabaseTests.setUp
    create = fixture.ExtractionDatabaseTests.create
    worker = fixture.ExtractionDatabaseTests.worker
    finish = fixture.ExtractionDatabaseTests.finish
    ready = fixture.ExtractionDatabaseTests.ready
    setup_interview = interview_fixture.InterviewDatabaseTests.setup_interview
    action = interview_fixture.InterviewDatabaseTests.action
    tick = interview_fixture.InterviewDatabaseTests.tick
    start = interview_fixture.InterviewDatabaseTests.start
    submit = interview_fixture.InterviewDatabaseTests.submit

    def test_completed_interview_link_delete_cleanup_preserves_learning(self):
        self.start()
        self.learning=LearningService(self.db)
        item=self.service.items(self.ta,self.s["id"])["items"][0]
        p=InterviewReviews(items=[{"item_id":item["id"]}])
        with self.assertRaises(ApiError):self.learning.from_interview(self.ta,self.s["id"],p,uuid4())
        self.submit();self.tick();self.tick();self.tick()
        s=self.service.detail(self.ta,self.s["id"]);self.assertEqual(s["status"],"completed")
        key=uuid4(); r=self.learning.from_interview(self.ta,s["id"],p,key)
        self.assertEqual(len(r["items"]),1)
        t=r["items"][0];self.assertEqual(len(t["links"]),1)
        self.assertEqual(self.learning.from_interview(self.ta,s["id"],p,key)["items"][0]["id"],t["id"])
        with self.assertRaises(ApiError):self.learning.from_interview(self.tb,s["id"],p,uuid4())
        self.service.remove(self.ta,s["id"],s["row_version"])
        self.assertEqual(self.learning.state(self.ta,item["question_id"])["review"]["links"],[])
        self.worker("SELECT app.interview_cleanup()")
        self.assertEqual(self.learning.state(self.ta,item["question_id"])["review"]["id"],t["id"])

    def test_invalid_link_null_and_wrong_ids_rejected_in_database(self):
        self.start()
        self.learning=LearningService(self.db)
        item=self.service.items(self.ta,self.s["id"])["items"][0]
        qv=LibraryService(self.db).detail(self.ta,item["question_id"])["question_version_id"]
        t=self.learning.write(self.ta,"review_add",item["question_id"],ReviewCreate(question_id=item["question_id"],question_version_id=qv),uuid4())["review"]
        from backend.modules.learning.service import call
        for invalid in (None,uuid4()):
            with self.db.authenticated(self.ta) as (c,_):
                with self.assertRaises(ApiError):
                    with c.begin_nested():call(c,"SELECT app.learning_link(:t,:i,NULL)",{"t":t["id"],"i":invalid})
