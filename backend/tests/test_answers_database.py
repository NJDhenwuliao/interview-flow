"""Real SQL tests; rollback-only synthetic sources and model results."""
import json
import os
import unittest
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.modules.answers.schemas import AnswerCreate, GeneralAnswerCreate, BatchAnswerCreate, AnswerAction, AnswerRevision, AnswerResult
from backend.modules.references.schemas import ReferenceInput, ReferenceUpdate, PreviewInput
from backend.modules.references.service import ReferenceService
from backend.modules.retrieval.service import RetrievalService
from backend.modules.answers.jobs import AnswerJobService
from backend.modules.answers.service import AnswerService
from backend.modules.library.schemas import LibraryFilter
from backend.tests import test_library_database as library_fixtures
from backend.tests.test_answers import ANSWER


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class AnswerDatabaseTests(unittest.TestCase):
    def test_answer_freezes_interview_context_and_rejects_changed_source(self):
        from backend.modules.library.schemas import ClassificationEdit
        q = self.library.detail(self.ta, self.qid)
        jid = self.answer_jobs.create(self.ta, self.qid,
            GeneralAnswerCreate(question_version_id=q["question_version_id"], consent=True), uuid4())["id"]
        job = self.worker("SELECT app.claim_answer()")
        context = job["interview_context"]
        self.assertEqual(job["prompt_version"], "answer_general_v4")
        self.assertTrue(context)
        self.assertEqual(context[0]["document_id"], str(q["sources"][0]["document_id"]))
        self.assertNotIn("candidate_background", context[0])
        source = q["sources"][0]
        self.library.classify(self.ta, self.qid, ClassificationEdit(row_version=q["row_version"],
            occurrence_id=source["occurrence_id"], classification_version=source["classification_version"],
            company_id=source["company_id"], role_id=source["role_id"], employment="internship",
            recruitment="campus", reason="更正训练背景"), uuid4())
        self.assertFalse(self.worker("SELECT app.finish_answer(:id,:lease,NULL,'{}','TEST_FAILURE')",
                         {"id": jid, "lease": job["lease_token"]}))
        self.assertEqual(self.answer_jobs.detail(self.ta, jid)["status"], "invalidated")

    def test_batch_enqueues_distinct_jobs_and_replays_without_paid_calls(self):
        questions=self.library.list(self.ta,LibraryFilter())['items']
        items=[{'question_id':q['id'],'question_version_id':q['question_version_id']} for q in questions]
        payload=BatchAnswerCreate(items=items,consent=True)
        key=uuid4()
        result=self.answer_jobs.create_batch(self.ta,payload,key)
        self.assertTrue(all(item['job_id'] for item in result['items']))
        self.assertEqual(self.answer_jobs.create_batch(self.ta,payload,key),result)
        ids=[item['job_id'] for item in result['items']]
        self.assertEqual(len(self.answer_jobs.batch_status(self.ta,ids)['items']),len(ids))
        self.assertEqual(self.answer_jobs.batch_status(self.tb,ids)['items'],[])
        foreign=self.answer_jobs.create_batch(self.tb,payload,uuid4())
        self.assertTrue(all(item['status']=='rejected' for item in foreign['items']))

    create = library_fixtures.LibraryDatabaseTests.create
    worker = library_fixtures.LibraryDatabaseTests.worker
    finish = library_fixtures.LibraryDatabaseTests.finish
    ready = library_fixtures.LibraryDatabaseTests.ready
    assert_status = library_fixtures.LibraryDatabaseTests.assert_status
    published = library_fixtures.LibraryDatabaseTests.published

    def setUp(self):
        library_fixtures.LibraryDatabaseTests.setUp(self)
        self.refs = ReferenceService(self.db)
        self.retrieval = RetrievalService(self.db)
        self.answer_jobs = AnswerJobService(self.db)
        self.answers = AnswerService(self.db)
        _, questions = self.published()
        self.qid = next(q["id"] for q in questions if "事务" in q["title"])
        self.ref_input = ReferenceInput(title="事务参考", raw_text="# 事务隔离\n事务隔离与数据库索引，缓存一致性。\n😀代码",
                                        technology="数据库", tech_version="测试版本", license_note="自编演示", authorization_ack=True)
        self.ref = self.refs.save(self.ta, self.ref_input, uuid4())

    def task(self):
        preview = self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[self.ref["id"]]))
        self.assertTrue(preview["can_generate"])
        payload = AnswerCreate(reference_ids=[self.ref["id"]], preview_hash=preview["preview_hash"],
                               model_config_id=self.model["id"], consent=True)
        jid = self.answer_jobs.create(self.ta, self.qid, payload, uuid4())["id"]
        return jid

    def generated(self):
        jid = self.task()
        job = self.worker("SELECT app.claim_answer()")
        self.assertEqual(job["id"], str(jid))
        self.assertTrue(self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
                         {"id": jid, "lease": job["lease_token"], "result": json.dumps(ANSWER)}))
        aid = self.answer_jobs.detail(self.ta, jid)["answer_id"]
        return jid, self.answers.detail(self.ta, aid)

    def test_reference_versions_private_and_exact(self):
        self.assert_status(404, lambda: self.refs.detail(self.tb, self.ref["id"]))
        chunks = self.refs.chunks(self.ta, self.ref["id"], None)["items"]
        for chunk in chunks:
            self.assertEqual(chunk["body"], self.ref["raw_text"][chunk["source_char_start"]:chunk["source_char_end"]])
        key = uuid4()
        changed = ReferenceUpdate(**{**self.ref_input.model_dump(), "raw_text": "事务新版本"}, row_version=self.ref["row_version"])
        new = self.refs.save(self.ta, changed, key, self.ref["id"])
        self.assertEqual(new["version_no"], 2)
        self.assertEqual(self.refs.save(self.ta, changed, key, self.ref["id"])["version_no"], 2)
        self.assertEqual(self.refs.version(self.ta, self.ref["id"], 1)["raw_text"], self.ref["raw_text"])
        self.assert_status(404, lambda: self.sources.remove(self.ta, self.ref["id"], new["row_version"]))

    def test_general_answer_without_references_uses_config_and_remains_private(self):
        from backend.modules.library.service import get_question
        with self.db.authenticated(self.ta) as (c, _):
            version = get_question(c, self.qid)["question_version_id"]
        payload = GeneralAnswerCreate(question_version_id=version, consent=True)
        key = uuid4()
        jid = self.answer_jobs.create(self.ta, self.qid, payload, key)["id"]
        self.assertEqual(self.answer_jobs.create(self.ta, self.qid, payload, key)["id"], jid)
        self.assertTrue(self.answer_jobs.detail(self.ta, jid)["dependencies_visible"])
        job = self.worker("SELECT app.claim_answer()")
        self.assertEqual(job["answer_mode"], "general")
        self.assertEqual(job["id"], str(jid))
        result = {**ANSWER, "limitations": "通用参考，未经资料核验", "sections": [
            {**s, "evidence": []} for s in ANSWER["sections"]]}
        self.assertTrue(self.worker("SELECT app.finish_answer(:id,:lease,CAST(:r AS jsonb),'{}',NULL)",
                                   {"id": jid, "lease": job["lease_token"], "r": json.dumps(result)}))
        aid = self.answer_jobs.detail(self.ta, jid)["answer_id"]
        answer = self.answers.detail(self.ta, aid)
        self.assertEqual(answer["answer_mode"], "general")
        self.assertEqual(answer["evidence"], [])
        self.assertTrue(answer["sections"])
        self.assert_status(404, lambda: self.answers.detail(self.tb, aid))
        # Unrelated reference deletion must not hide a general answer.
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assertEqual(self.answers.detail(self.ta, aid)["id"], aid)
        self.answers.action(self.ta, aid, AnswerAction(row_version=answer["row_version"]))
        adopted = self.answers.detail(self.ta, aid)
        revised = self.answers.revise(self.ta, aid, AnswerRevision(row_version=adopted["row_version"],
                                      reason="个人修订", result=result), uuid4())
        self.assertEqual(revised["sections"][0]["citations"], [])

    def test_answer_models_have_independent_default_and_worker_support(self):
        from backend.modules.model_configs.schemas import ModelInput
        config = self.models.save(self.ta, ModelInput(name="参考答案专用", purpose="answer",
            provider="openai_compatible", base_url="https://answers.example.com/v1",
            model="answer-model", api_key="offline-test-key", is_default=True))
        self.assertTrue(next(m for m in self.models.list(self.ta) if m["id"] == self.model["id"])["is_default"])
        self.assertNotIn("key_ciphertext", config)
        self.assertEqual(self.models.list(self.tb), [])
        self.model = config
        _, answer = self.generated()
        self.assertTrue(answer["sections"])

    def test_preview_invalidates_on_reference_change(self):
        preview = self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[self.ref["id"]]))
        self.refs.save(self.ta, ReferenceUpdate(**self.ref_input.model_dump(), row_version=self.ref["row_version"]), uuid4(), self.ref["id"])
        self.assert_status(409, lambda: self.answer_jobs.create(self.ta, self.qid, AnswerCreate(
            reference_ids=[self.ref["id"]], preview_hash=preview["preview_hash"], model_config_id=self.model["id"], consent=True), uuid4()))

    def test_generated_answer_citations_adopt_revision_withdraw(self):
        jid, answer = self.generated()
        self.assertEqual(answer["sections"][0]["citations"][0]["label"], "E1")
        self.assertFalse(answer["is_current"])
        self.assert_status(404, lambda: self.answers.detail(self.tb, answer["id"]))
        self.answers.action(self.ta, answer["id"], AnswerAction(row_version=answer["row_version"]))
        current = self.answers.detail(self.ta, answer["id"])
        self.assertTrue(current["is_current"])
        key = uuid4()
        payload = AnswerRevision(row_version=current["row_version"], reason="修正文案", result=AnswerResult.model_validate(ANSWER))
        revised = self.answers.revise(self.ta, current["id"], payload, key)
        self.assertEqual(revised["version_no"], 2)
        self.assertEqual(self.answers.revise(self.ta, current["id"], payload, key)["id"], revised["id"])
        self.answers.action(self.ta, revised["id"], AnswerAction(row_version=revised["row_version"]), withdraw=True)
        self.assert_status(404, lambda: self.answers.detail(self.ta, revised["id"]))
        self.assert_status(410, lambda: self.answers.revise(self.ta, current["id"], payload, key))

    def test_delete_reference_hides_all_derived_answer_content(self):
        jid, answer = self.generated()
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assert_status(404, lambda: self.answers.detail(self.ta, answer["id"]))
        self.assertEqual(self.answers.list(self.ta, self.qid)["items"], [])
        self.assertFalse(self.answer_jobs.detail(self.ta, jid)["dependencies_visible"])
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.answer_sections")), 0)
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.answer_citations")), 0)

    def test_cancel_and_late_completion(self):
        jid = self.task()
        claim = self.worker("SELECT app.claim_answer()")
        job = self.answer_jobs.detail(self.ta, jid)
        self.answer_jobs.cancel(self.ta, jid, job["row_version"])
        self.assertFalse(self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
                         {"id": jid, "lease": claim["lease_token"], "result": json.dumps(ANSWER)}))
        self.assertEqual(self.answers.list(self.ta, self.qid)["items"], [])

    def test_reference_change_invalidates_running_job(self):
        jid = self.task()
        claim = self.worker("SELECT app.claim_answer()")
        self.refs.save(self.ta, ReferenceUpdate(**self.ref_input.model_dump(), row_version=self.ref["row_version"]), uuid4(), self.ref["id"])
        self.assertFalse(self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
                         {"id": jid, "lease": claim["lease_token"], "result": json.dumps(ANSWER)}))
        self.assertEqual(self.answer_jobs.detail(self.ta, jid)["status"], "invalidated")

    def test_unknown_citation_rejected_in_database(self):
        jid = self.task()
        claim = self.worker("SELECT app.claim_answer()")
        bad = json.loads(json.dumps(ANSWER))
        bad["sections"][0]["evidence"] = ["E8"]
        with self.assertRaises(DBAPIError):
            self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
                        {"id": jid, "lease": claim["lease_token"], "result": json.dumps(bad)})
        self.assertEqual(self.answers.list(self.ta, self.qid)["items"], [])

    def test_worker_cannot_read_reference_tables(self):
        for table in ("answer_sections", "retrieval_chunks", "answer_generation_jobs"):
            with self.assertRaises(DBAPIError):
                self.worker(f"SELECT count(*) FROM app.{table}")

    def test_answer_job_idempotency_budget_and_no_automatic_retry(self):
        p = self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[self.ref["id"]]))
        payload = AnswerCreate(reference_ids=[self.ref["id"]], preview_hash=p["preview_hash"], model_config_id=self.model["id"], consent=True)
        key = uuid4()
        jid = self.answer_jobs.create(self.ta, self.qid, payload, key)["id"]
        self.assertEqual(self.answer_jobs.create(self.ta, self.qid, payload, key)["id"], jid)
        claim = self.worker("SELECT app.claim_answer()")
        self.worker("SELECT app.finish_answer(:id,:lease,NULL,'{}','MODEL_OUTCOME_UNKNOWN')",
                    {"id": jid, "lease": claim["lease_token"]})
        self.assertIsNone(self.worker("SELECT app.claim_answer()"))
        self.assertEqual(self.answer_jobs.detail(self.ta, jid)["attempts"], 1)
        self.assertEqual(self.answer_jobs.create(self.ta, self.qid, payload, key)["id"], jid)
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT app.answer_budget()"))["daily"], 1)
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assert_status(410, lambda: self.answer_jobs.create(self.ta, self.qid, payload, key))

    def test_updated_reference_preserves_history_but_blocks_adoption(self):
        _, answer = self.generated()
        self.refs.save(self.ta, ReferenceUpdate(**self.ref_input.model_dump(), row_version=self.ref["row_version"]), uuid4(), self.ref["id"])
        old = self.answers.detail(self.ta, answer["id"])
        self.assertTrue(old["references_updated"])
        self.assertEqual(old["evidence"][0]["version_no"], 1)
        self.assert_status(409, lambda: self.answers.action(self.ta, old["id"], AnswerAction(row_version=old["row_version"])))

    def test_question_change_marks_stale_and_source_removal_hides(self):
        from backend.modules.library.schemas import QuestionEdit
        _, answer = self.generated()
        question = self.library.detail(self.ta, self.qid)
        self.library.edit(self.ta, self.qid, QuestionEdit(row_version=question["row_version"],
            title="解释事务隔离与实现", question_kind="concept", topic_labels=[], reason="细化题意"), uuid4())
        self.assertTrue(self.answers.detail(self.ta, answer["id"])["stale"])
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.assert_status(404, lambda: self.answers.detail(self.ta, answer["id"]))

    def test_no_evidence_no_job_and_foreign_reference_rejected(self):
        mismatched = self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[self.ref["id"]],
                                              tech_version="不兼容版本"))
        self.assertFalse(mismatched["can_generate"])
        other = self.refs.save(self.ta, ReferenceInput(title="无关", raw_text="abcdef", license_note="自编",
                               authorization_ack=True), uuid4())
        p = self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[other["id"]]))
        self.assertFalse(p["can_generate"])
        self.assert_status(422, lambda: self.answer_jobs.create(self.ta, self.qid, AnswerCreate(
            reference_ids=[other["id"]], preview_hash=p["preview_hash"], model_config_id=self.model["id"], consent=True), uuid4()))
        foreign = self.refs.save(self.tb, self.ref_input, uuid4())
        self.assert_status(404, lambda: self.retrieval.preview(self.ta, self.qid, PreviewInput(reference_ids=[foreign["id"]])))

    def test_insufficient_evidence_does_not_create_answer(self):
        jid = self.task()
        claim = self.worker("SELECT app.claim_answer()")
        self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),CAST(:usage AS jsonb),NULL)",
                    {"id": jid, "lease": claim["lease_token"], "usage": '{"total_tokens":20}', "result": json.dumps(
                        {"coverage": "insufficient", "limitations": "资料不足", "sections": []})})
        self.assertEqual(self.answer_jobs.detail(self.ta, jid)["status"], "insufficient_evidence")
        self.assertEqual(self.answers.list(self.ta, self.qid)["items"], [])

    def test_cross_question_provenance_and_status_write_are_rejected(self):
        jid, answer = self.generated()
        # A fresh job avoids the one-original-answer uniqueness constraint
        # masking the exact-question foreign key this test is meant to exercise.
        provenance_job = self.task()
        with self.db.authenticated(self.ta) as (c, _):
            with self.assertRaises(DBAPIError):
                with c.begin_nested():
                    c.execute(text("UPDATE app.answer_generation_jobs SET status='queued' WHERE id=:id"), {"id": jid})
            other = c.execute(text("SELECT id,current_version_id FROM app.questions WHERE id<>:q LIMIT 1"),
                              {"q": self.qid}).mappings().one()
            aset = c.scalar(text("""INSERT INTO app.answer_sets
              (workspace_id,owner_user_id,question_workspace_id,question_id,audience_kind,context_key)
              SELECT workspace_id,owner_user_id,workspace_id,id,'general','cross-question-test'
              FROM app.questions WHERE id=:q RETURNING id"""), {"q": other["id"]})
            with self.assertRaises(DBAPIError) as mismatch:
                with c.begin_nested():
                    c.execute(text("""INSERT INTO app.answer_versions
                      (workspace_id,answer_set_id,version_no,created_by,content_hash,question_workspace_id,
                       question_id,question_version_id,generation_job_id,coverage)
                      SELECT workspace_id,:aset,1,owner_user_id,'test',workspace_id,id,current_version_id,:job,'complete'
                      FROM app.questions WHERE id=:q"""), {"aset": aset, "job": provenance_job, "q": other["id"]})
            self.assertEqual(mismatch.exception.orig.sqlstate, "23503")

    def test_revoked_reference_invalidates_queued_job_before_claim(self):
        jid = self.task()
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        claim = self.worker("SELECT app.claim_answer()")
        self.assertEqual(claim, {"skipped": True})
        self.assertEqual(self.answer_jobs.detail(self.ta, jid)["status"], "invalidated")
        self.assertIsNone(self.worker("SELECT app.claim_answer()"))

    def test_expired_lease_rejects_late_result_and_never_retries(self):
        jid = self.task()
        claim = self.worker("SELECT app.claim_answer()")
        self.c.execute(text("""UPDATE app.answer_generation_jobs
          SET lease_until=clock_timestamp()-interval '1 minute' WHERE id=:id"""), {"id": jid})
        self.assertFalse(self.worker("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
                         {"id": jid, "lease": claim["lease_token"], "result": json.dumps(ANSWER)}))
        self.assertIsNone(self.worker("SELECT app.claim_answer()"))
        job = self.answer_jobs.detail(self.ta, jid)
        self.assertEqual(job["error_code"], "MODEL_OUTCOME_UNKNOWN")
        self.assertEqual(job["attempts"], 1)
