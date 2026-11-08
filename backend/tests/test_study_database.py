"""Rollback-only PostgreSQL coverage for private study tasks and source lifecycle."""
import json
import os
import unittest
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.tests import test_answers_database as fixture
from backend.modules.study.schemas import StudyAnchor, StudyPreviewInput, StudySend, StudyNote, StudyDelete, StudyVersion
from backend.modules.study.service import StudyService
from backend.modules.learning.service import LearningService
from backend.modules.learning.schemas import NoteUpdate
from backend.modules.answers.schemas import AnswerAction
from backend.modules.library.schemas import QuestionEdit
from backend.modules.model_configs.schemas import ModelUpdate
from backend.core.errors import ApiError

RESULT = {"status": "answered", "mode": "grounded", "sections": [
    {"kind": "explanation", "title": "事务隔离", "body": "这是演示解释。", "evidence": ["E1"]}],
    "limitations": "引用仍需核对", "suggested_questions": ["请给一个例子"]}


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in isolated PostgreSQL")
class StudyDatabaseTests(unittest.TestCase):
    def test_selection_retains_paragraph_and_pins_version(self):
        self.setup_study(answer=True)
        source = self.answer['sections'][0]
        whole = source['body']
        focus = whole[2:5]
        q = self.library.detail(self.ta,self.qid,include_sources=False)
        anchor = StudyAnchor(question_id=self.qid,question_version_id=q['question_version_id'],
            anchor_kind='answer_section',answer_version_id=self.answer['id'],answer_section_id=source['id'],
            start_cp=2,end_cp=5,selected_text=focus)
        thread = self.study.create(self.ta,anchor,uuid4())['thread']
        self.assertEqual(thread['selected_text'],focus)
        self.assertIn(whole,thread['context_text'])
        self.assertIn(source['title'],thread['context_text'])
        with self.assertRaises(ApiError) as denied:
            self.study.thread(self.tb,thread['id'])
        self.assertEqual(denied.exception.status,404)
        with self.c.begin_nested():
            self.c.execute(text('SET LOCAL ROLE interviewflow_auth_executor'))
            window=self.c.scalar(text('SELECT app.study_context_window(:body,:first,:last)'),
                {'body':'无关上一段\n\nAAA😀关键词BBB\n\n无关下一段','first':len('无关上一段\n\nAAA😀'),'last':len('无关上一段\n\nAAA😀关键词')})
            self.assertEqual(window,'AAA😀关键词BBB')
            self.c.execute(text('RESET ROLE'))

    setUp = fixture.AnswerDatabaseTests.setUp
    published = fixture.AnswerDatabaseTests.published
    create = fixture.AnswerDatabaseTests.create
    worker = fixture.AnswerDatabaseTests.worker
    finish = fixture.AnswerDatabaseTests.finish
    ready = fixture.AnswerDatabaseTests.ready
    task = fixture.AnswerDatabaseTests.task
    generated = fixture.AnswerDatabaseTests.generated

    def setup_study(self, answer=False):
        self.study = StudyService(self.db)
        q = self.library.detail(self.ta, self.qid)
        if answer:
            _, a = self.generated()
            s = a["sections"][0]
            anchor = StudyAnchor(question_id=self.qid, question_version_id=q["question_version_id"],
                anchor_kind="answer_section_whole", answer_version_id=a["id"], answer_section_id=s["id"])
            self.answer = a
        else:
            anchor = StudyAnchor(question_id=self.qid, question_version_id=q["question_version_id"], anchor_kind="question_whole")
        self.t = self.study.create(self.ta, anchor, uuid4())["thread"]
        return anchor

    def preview(self, retry=None, mode="grounded", key=None):
        self.t = self.study.thread(self.ta, self.t["id"])
        payload = StudyPreviewInput(row_version=self.t["row_version"], question="请解释事务隔离",
            reference_ids=[self.ref["id"]] if mode == "grounded" else [], mode=mode,
            model_config_id=self.model["id"], model_config_version=self.model["row_version"],
            retry_job_id=retry)
        self.p = self.study.prepare(self.ta, self.t["id"], payload, key or uuid4())["preview"]
        return payload

    def send(self, retry=None, key=None):
        p = StudySend(row_version=retry["row_version"] if retry else self.t["row_version"],
            preview_id=self.p["id"], preview_hash=self.p["preview_hash"], consent=True)
        r = self.study.action(self.ta, "retry" if retry else "send", retry["id"] if retry else self.t["id"], p, key or uuid4())
        self.jid = r["receipt"]["job_id"]
        return p

    def complete(self, result=None, error=None, publish=True):
        claimed = self.worker("SELECT app.claim_study()")
        self.assertEqual(claimed["id"], str(self.jid))
        request = self.worker("SELECT app.mark_study_started(:id,:lease)", {"id": self.jid, "lease": claimed["lease_token"]})
        self.assertTrue(request)
        self.assertIsNone(self.worker("SELECT app.mark_study_started(:id,:lease)", {"id": self.jid, "lease": claimed["lease_token"]}))
        self.assertTrue(self.worker("SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),'{}',:e)",
            {"id": self.jid, "lease": claimed["lease_token"], "r": json.dumps(result or RESULT) if not error else None, "e": error}))
        if publish and not error:
            self.assertTrue(self.worker("SELECT app.publish_study(:id)", {"id": self.jid}))

    def test_private_idempotent_preview_send_and_publish(self):
        anchor = self.setup_study()
        with self.assertRaises(ApiError): self.study.thread(self.tb, self.t["id"])
        self.assertEqual(self.study.threads(self.tb, self.qid)["items"], [])
        key = uuid4(); payload = self.preview(key=key)
        self.assertTrue(self.p["evidence"])
        self.assertEqual(self.study.prepare(self.ta, self.t["id"], payload, key)["preview"]["id"], self.p["id"])
        key = uuid4(); p = self.send(key=key)
        replay = self.study.action(self.ta, "send", self.t["id"], p, key)
        self.assertEqual(replay["receipt"]["job_id"], self.jid)
        self.complete(publish=False)
        self.assertEqual(self.study.job(self.ta, self.jid)["status"], "publishing")
        self.assertTrue(self.worker("SELECT app.claim_study()")["publish_only"])
        self.assertTrue(self.worker("SELECT app.publish_study(:id)", {"id": self.jid}))
        self.assertTrue(self.worker("SELECT app.publish_study(:id)", {"id": self.jid}))
        items = self.study.messages(self.ta, self.t["id"])["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["evidence"][0]["label"], "E1")
        with self.assertRaises(DBAPIError): self.worker("SELECT count(*) FROM app.study_messages")

    def test_source_delete_propagates_to_exported_note_and_messages(self):
        self.setup_study(); self.preview(); self.send(); self.complete()
        msg = self.study.messages(self.ta, self.t["id"])["items"][-1]
        p = StudyNote(row_version=msg["row_version"], body="编辑过的AI笔记")
        first = self.study.action(self.ta, "note", msg["id"], p, uuid4())
        again = self.study.action(self.ta, "note", msg["id"], p, uuid4())
        nid = first["receipt"]["note_id"]
        self.assertEqual(nid, again["receipt"]["note_id"])
        learning = LearningService(self.db)
        self.assertEqual(learning.note(self.ta, nid)["source_mode"], "linked")
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assertFalse(self.study.thread(self.ta, self.t["id"])["available"])
        self.assertEqual(self.study.messages(self.ta, self.t["id"])["items"], [])
        self.assertEqual(self.c.scalar(text("SELECT body_markdown FROM app.learning_notes WHERE id=:n"), {"n": nid}), "")
        self.assertTrue(self.study.unavailable(self.ta)["items"])
        self.assertTrue(any(r["id"] == nid for r in learning.unavailable(self.ta)["items"]))
        with self.assertRaises(ApiError): learning.note(self.ta, nid)

    def test_unknown_retry_and_cancel_fence(self):
        self.setup_study(); self.preview(); self.send(); self.complete(error="MODEL_OUTCOME_UNKNOWN")
        j = self.study.job(self.ta, self.jid)
        self.assertEqual(j["status"], "outcome_unknown")
        self.assertTrue(j["can_retry"])
        self.assertIsNone(self.worker("SELECT app.claim_study()"))
        self.preview(retry=j["id"]); self.send(retry=j)
        claim = self.worker("SELECT app.claim_study()")
        self.worker("SELECT app.mark_study_started(:id,:lease)", {"id": self.jid, "lease": claim["lease_token"]})
        current = self.study.job(self.ta, self.jid)
        self.study.action(self.ta, "cancel", self.jid, StudyVersion(row_version=current["row_version"]), uuid4())
        self.assertFalse(self.worker("SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),'{}',NULL)",
            {"id": self.jid, "lease": claim["lease_token"], "r": json.dumps(RESULT)}))

    def test_stream_progress_is_visible_only_during_execution_and_cleared_on_completion(self):
        self.setup_study(); self.preview(); self.send()
        claim = self.worker("SELECT app.claim_study()")
        self.assertEqual(claim["id"], str(self.jid))
        self.worker("SELECT app.mark_study_started(:id,:lease)",
                    {"id": self.jid, "lease": claim["lease_token"]})
        output = "## 概念解释\n\n流式内容"
        self.assertTrue(self.worker(
            "SELECT app.study_progress(:id,:lease,:output)",
            {"id": self.jid, "lease": claim["lease_token"], "output": output},
        ))
        self.assertEqual(self.study.progress(self.ta, self.jid)["text"], output)

        self.assertTrue(self.worker(
            "SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),'{}',NULL)",
            {"id": self.jid, "lease": claim["lease_token"], "r": json.dumps(RESULT)},
        ))
        self.assertEqual(self.study.progress(self.ta, self.jid)["status"], "publishing")
        self.assertEqual(self.study.progress(self.ta, self.jid)["text"], output)
        self.assertTrue(self.worker("SELECT app.publish_study(:id)", {"id": self.jid}))
        progress = self.study.progress(self.ta, self.jid)
        self.assertEqual(progress["status"], "succeeded")
        self.assertEqual(progress["text"], "")

    def test_delete_impact_and_independent_note(self):
        self.setup_study(); self.preview(mode="general"); self.send()
        general = {**RESULT, "mode": "general", "sections": [{**RESULT["sections"][0], "evidence": []}]}
        self.complete(result=general)
        msg = self.study.messages(self.ta, self.t["id"])["items"][-1]
        nid = self.study.action(self.ta, "note", msg["id"], StudyNote(row_version=msg["row_version"], body="AI草稿"), uuid4())["receipt"]["note_id"]
        learning = LearningService(self.db); note = learning.note(self.ta, nid)
        self.study.action(self.ta, "independent", nid, StudyNote(row_version=note["row_version"], body="我整理的理解"), uuid4())
        impact = self.study.impact(self.ta, self.t["id"])
        self.assertEqual(impact["linked_notes"], 0)
        self.study.action(self.ta, "delete", self.t["id"], StudyDelete(row_version=impact["row_version"], impact_revision=impact["impact_revision"]), uuid4())
        self.assertFalse(self.study.thread(self.ta, self.t["id"])["available"])
        self.assertEqual(learning.note(self.ta, nid)["body"], "我整理的理解")

    def test_answer_withdrawal_and_unicode_selection(self):
        self.setup_study(answer=True)
        self.preview(); self.send(); self.complete()
        self.answers.action(self.ta, self.answer["id"], AnswerAction(row_version=self.answer["row_version"]), withdraw=True)
        self.assertFalse(self.study.thread(self.ta, self.t["id"])["available"])

    def test_preview_and_selection_invalid_payloads(self):
        self.setup_study()
        self.preview()
        bad = StudySend(row_version=self.t["row_version"], preview_id=self.p["id"], preview_hash="a"*64, consent=True)
        with self.assertRaises(ApiError): self.study.action(self.ta, "send", self.t["id"], bad, uuid4())
        q = self.library.detail(self.ta, self.qid)
        bad_anchor = StudyAnchor(question_id=self.qid, question_version_id=q["question_version_id"],
            anchor_kind="question_title", start_cp=0, end_cp=1, selected_text="错")
        with self.assertRaises(ApiError): self.study.create(self.ta, bad_anchor, uuid4())

    def test_worker_invalid_response_finishes_failed_without_stuck_publication(self):
        self.setup_study(); self.preview(); self.send()
        claimed = self.worker("SELECT app.claim_study()")
        self.worker("SELECT app.mark_study_started(:id,:lease)", {"id": self.jid, "lease": claimed["lease_token"]})
        malformed = {**RESULT, "sections": [{"kind": "explanation", "title": "标题", "evidence": ["E1"]}]}
        self.assertTrue(self.worker("SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),'{}',NULL)",
            {"id": self.jid, "lease": claimed["lease_token"], "r": json.dumps(malformed)}))
        job = self.study.job(self.ta, self.jid)
        self.assertEqual((job["status"], job["error_code"]), ("failed", "STUDY_INVALID"))
        self.assertIsNone(self.worker("SELECT app.claim_study()"))
        self.assertEqual(len(self.study.messages(self.ta, self.t["id"])["items"]), 1)

    def test_unconsumed_preview_cannot_reveal_withdrawn_evidence(self):
        self.setup_study(); self.preview()
        pid = self.p["id"]
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        with self.assertRaises(ApiError):
            self.study.preview(self.ta, pid)
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.study_evidence WHERE preview_id=:p"), {"p": pid}), 0)
        self.assertTrue(self.study.thread(self.ta, self.t["id"])["available"])

    def test_question_revision_archives_discussion_without_resending(self):
        self.setup_study(); self.preview(); self.send(); self.complete()
        question = self.library.detail(self.ta, self.qid)
        self.library.edit(self.ta, self.qid, QuestionEdit(row_version=question["row_version"],
            title="事务隔离的新表述", question_kind="concept", topic_labels=[], reason="自编修正"), uuid4())
        thread = self.study.thread(self.ta, self.t["id"])
        self.assertTrue(thread["available"])
        self.assertFalse(thread["can_continue"])
        self.assertEqual(len(self.study.messages(self.ta, thread["id"])["items"]), 2)
        with self.assertRaises(ApiError): self.preview()

    def test_model_revision_before_worker_start_prevents_paid_request(self):
        self.setup_study(); self.preview(); self.send()
        claim = self.worker("SELECT app.claim_study()")
        self.models.save(self.ta, ModelUpdate(name="配置更新", row_version=self.model["row_version"]), self.model["id"])
        self.assertIsNone(self.worker("SELECT app.mark_study_started(:id,:lease)",
            {"id": self.jid, "lease": claim["lease_token"]}))
        self.assertEqual(self.study.job(self.ta, self.jid)["status"], "context_invalid")
