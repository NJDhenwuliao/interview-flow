"""Opt-in synthetic PostgreSQL, rollback fixtures and a model substitute."""
import json
import os
import unittest
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.modules.mock_interviews.schemas import MockCreate, MockSend, MockVersion
from backend.modules.mock_interviews.service import MockInterviewService
from backend.modules.practice.schemas import PracticeChoice, PracticeDraft, PracticeSubmit
from backend.modules.practice.service import PracticeService
from backend.tests import test_extraction_database as fixture
from backend.tests.test_coaching_database import FakeModel
from backend.tests.test_interview_database import WorkerEngine
from backend.workers.coaching import process_one


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in isolated PostgreSQL")
class PracticeDatabaseTests(unittest.TestCase):
    setUp = fixture.ExtractionDatabaseTests.setUp
    assert_status = fixture.ExtractionDatabaseTests.assert_status
    worker = fixture.ExtractionDatabaseTests.worker

    def setup_source(self):
        self.practice = PracticeService(self.db)
        self.mock = MockInterviewService(self.db, practice=self.practice)
        self.engine = WorkerEngine(self.c)
        substitute = FakeModel()
        calls = []

        def model(config, messages, **options):
            data = json.loads(messages[1]["content"])
            if "baseline" in data:
                self.assertNotIn("personalization", data)
                self.assertEqual(data["answer"], "我会按退避策略重试。")
                calls.append(data)
                result = {"before": {"grade": "missing"} if data["baseline"] else None,
                          "after": {"grade": "partial", "quote": "按退避策略重试"},
                          "feedback": "说明了重试。", "next_step": "说明上限和兜底。", "sample": "我会设定重试上限。"}
                return json.dumps(result, ensure_ascii=False), {}
            raw, usage = substitute.call(config, messages, **options)
            result = json.loads(raw)
            if "score" in result:
                q, a = data["messages"][:2]
                result["practice_candidates"] = [{"criterion": "recovery", "question_id": q["id"],
                                                  "message_id": a["id"], "quote": a["body"]}]
            elif result["control"]["action"] == "ask_new":
                result["utterance"] = "数据库已提交，删缓存失败怎么办？"
            return json.dumps(result, ensure_ascii=False), usage

        self.model = type("Substitute", (), {"call": staticmethod(model)})()
        self.model_calls = calls
        session = self.mock.create(self.ta, MockCreate(role="Java后端实习", use_bank=False, consent=True), uuid4())
        self.sid = session["id"]
        self.tick("live")
        session = self.mock.detail(self.ta, self.sid)
        self.mock.send(self.ta, self.sid, MockSend(row_version=session["row_version"], current_question_id=session["current_question_id"],
                            body="先更新数据库，再删缓存。"), uuid4())
        self.tick("live")
        session = self.mock.detail(self.ta, self.sid)
        self.mock.action(self.ta, self.sid, "finish", MockVersion(row_version=session["row_version"]), uuid4())
        self.tick("review")
        report = self.mock.report(self.ta, self.sid)
        self.assertEqual(len(report["practice_suggestions"]), 1)
        self.card = report["practice_suggestions"][0]

    def tick(self, lane):
        return process_one(self.engine, self.model, lane)

    def choose(self, action, criterion="recovery"):
        return self.practice.choose(self.ta, self.sid, PracticeChoice(action=action, criterion=criterion,
                            root_id=self.card["root_id"], review_id=self.card["review_id"]))["id"]

    def test_one_click_saved_draft_private_retry_and_paired_result(self):
        self.setup_source()
        target = self.choose("save")
        self.assertEqual(self.practice.list(self.ta)["items"][0]["disposition"], "saved")
        self.assertEqual(self.practice.list(self.tb)["items"], [])
        self.assert_status(404, lambda: self.practice.detail(self.tb, target))
        self.assertEqual(self.choose("open"), target)
        a = self.practice.detail(self.ta, target)["attempt"]
        self.assertEqual(a["id"], self.practice.start(self.ta, target, uuid4())["id"])
        data = PracticeDraft(row_version=a["row_version"], body="我会按退避策略重试。")
        saved = self.practice.draft(self.ta, target, a["id"], data)
        self.assert_status(409, lambda: self.practice.draft(self.ta, target, a["id"], data))
        self.assertEqual(self.practice.detail(self.ta, target)["attempt"]["body"], data.body)
        submission = PracticeSubmit(row_version=saved["row_version"], body=data.body)
        key = uuid4()
        job = self.practice.submit(self.ta, target, a["id"], submission, key)
        self.assertEqual(self.practice.submit(self.ta, target, a["id"], submission, key), job)
        self.assertFalse(self.tick("live"))
        self.assertFalse(self.tick("learning"))
        self.assertTrue(self.tick("practice"))
        value = self.practice.detail(self.ta, target)["attempt"]
        self.assertEqual(value["result"]["comparison"], "improved")
        self.assertEqual(value["result"]["after"]["quote"], "按退避策略重试")
        self.assertEqual(len(self.model_calls), 1)
        self.assertNotIn("sample", value["result"])
        self.assertIn("重试上限", self.practice.reference(self.ta, target, a["id"])["sample"])
        again = self.practice.start(self.ta, target, uuid4())["id"]
        self.assertEqual(self.practice.detail(self.ta, target, again)["attempt"]["assistance"], 3)
        self.practice.forget(self.ta, target, again)
        self.choose("dismiss")
        self.assertEqual(self.mock.report(self.ta, self.sid)["practice_suggestions"], [])
        self.assertIsNotNone(self.practice.detail(self.ta, target)["attempt"]["result"])
        self.practice.forget(self.ta, target, a["id"])
        self.assertIsNone(self.practice.detail(self.ta, target)["attempt"])
        with self.assertRaises(DBAPIError), self.c.begin_nested():
            self.worker("SELECT count(*) FROM app.practice_attempts")

    def test_unknown_outcome_no_replay_and_withdrawal_before_dispatch(self):
        self.setup_source()
        target = self.choose("open", "original")
        a = self.practice.detail(self.ta, target)["attempt"]
        job = self.practice.submit(self.ta, target, a["id"],
                    PracticeSubmit(row_version=a["row_version"], body="我会按退避策略重试。"), uuid4())
        lease = self.worker("SELECT app.coaching_claim('practice')")
        data = self.worker("SELECT app.coaching_start(:id,:lease)", {"id": job["id"], "lease": lease["lease"]})
        self.assertEqual(data["payload"]["baseline"], [])
        self.c.execute(text("UPDATE app.coaching_jobs SET lease_until=now()-interval '1 minute' WHERE id=:j"), {"j": job["id"]})
        unknown = self.practice.detail(self.ta, target)["attempt"]
        self.assertEqual(unknown["status"], "outcome_unknown")
        self.assertFalse(self.tick("practice"))
        self.practice.submit(self.ta, target, a["id"], PracticeSubmit(row_version=unknown["row_version"],
                             body=unknown["body"], retry=True), uuid4())
        self.c.execute(text("UPDATE app.mock_interview_sessions SET deleted_at=now() WHERE id=:s"), {"s": self.sid})
        self.assertFalse(self.tick("practice"))
        self.assertEqual(len(self.model_calls), 0)
        retained = self.practice.detail(self.ta, target)
        self.assertFalse(retained["available"])
        self.assertEqual(retained["messages"], [])
        self.assertEqual(retained["attempt"]["body"], unknown["body"])
