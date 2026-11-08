import unittest
from uuid import uuid4
from unittest.mock import Mock

from backend.modules.answers.schemas import AnswerResult, AnswerRevision, validate_citations
from backend.modules.references.schemas import ReferenceInput, PreviewInput
from backend.modules.references.chunking import split_reference, tokens


ANSWER = {"coverage": "complete", "limitations": "", "sections": [
    {"kind": "summary", "title": "面试口述版", "body": "事务通过隔离级别控制并发读写的可见性。", "evidence": ["E1"]},
    {"kind": "pitfall", "title": "注意边界", "body": "应结合具体数据库版本讨论。", "evidence": ["E1"]},
]}


class AnswerContractTests(unittest.TestCase):
    def test_unicode_chunks_exact_and_bounded(self):
        body = "# 标题😀\n事务隔离\n\n```sql\n"+("SELECT 1; --😀\n"*250)+"```\n结尾"
        chunks = split_reference(body)
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertEqual(chunk["body"], body[chunk["start"]:chunk["end"]])
            self.assertLessEqual(len(chunk["body"]), 1800)
        self.assertTrue(any(c["code"] for c in chunks))

    def test_technical_tokens(self):
        self.assertIn("事务", tokens("解释事务隔离级别"))
        self.assertIn("postgresql", tokens("PostgreSQL 18.3"))
        self.assertEqual(tokens("并发并发"), tokens("并发并发"))

    def test_fragmented_content_is_bounded(self):
        self.assertLess(len(split_reference("# x\n"*6000)), 80)
        with self.assertRaises(ValueError):
            split_reference("```\nx\n```\n\n"*90)

    def test_evaluation_draft_missing_and_unknown_ids(self):
        from backend.evaluation.answers import CORPUS, evaluate
        self.assertTrue(all(not r["human_verified"] for r in CORPUS))
        metrics = evaluate({"items": []}, "test")
        self.assertEqual(metrics["missing"], 6)
        self.assertEqual(metrics["recall_at_k"], 0)
        with self.assertRaises(ValueError):
            evaluate({"items": [{"id": "unknown", "ranked_chunk_ids": []}]})

    def test_reference_normalization_and_url(self):
        data = dict(title="测试", raw_text="\ufeffa\r\nb", license_note="自编", authorization_ack=True)
        self.assertEqual(ReferenceInput(**data).raw_text, "a\nb")
        for url in ("javascript:alert(1)", "https://user:secret@example.test", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                ReferenceInput(**data, source_url=url)
        with self.assertRaises(ValueError):
            ReferenceInput(**{**data, "raw_text": " "*10})

    def test_answer_schema_and_fabricated_citations(self):
        result = AnswerResult.model_validate(ANSWER)
        validate_citations(result, {"E1"})
        with self.assertRaises(ValueError):
            validate_citations(result, {"E2"})
        with self.assertRaises(ValueError):
            AnswerResult.model_validate({**ANSWER, "coverage": "insufficient"})
        self.assertEqual(AnswerResult(coverage="insufficient", limitations="资料未涉及", sections=[]).sections, [])

    def test_invalid_unicode_rejected_before_database_and_model_io(self):
        data = dict(title="资料", raw_text="事务", license_note="自编", authorization_ack=True)
        for field in ("title", "raw_text", "license_note", "source_note", "technology", "tech_version", "source_url"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                ReferenceInput(**{**data, field: "\ud800"})
        for field in ("technology", "tech_version"):
            for invalid in ("\ud800", "\x00"):
                with self.subTest(field=field, invalid=repr(invalid)), self.assertRaises(ValueError):
                    PreviewInput(reference_ids=[uuid4()], **{field: invalid})
        with self.assertRaises(ValueError):
            AnswerResult.model_validate({**ANSWER, "limitations": "\ud800"})
        with self.assertRaises(ValueError):
            AnswerRevision(row_version=1, reason="\ud800", result=ANSWER)
        with self.assertRaises(ValueError):
            AnswerResult.model_validate({**ANSWER, "sections": [{**ANSWER["sections"][0], "title": "  "}]})

    def test_answer_worker_retains_usage_on_invalid_result(self):
        from backend.workers.answers import process_one
        connection = Mock()
        engine = Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        job = {"id": str(uuid4()), "lease_token": str(uuid4()), "title": "事务", "evidence": [{"label": "E1", "body": "资料"}]}
        connection.scalar.side_effect = [job, True]
        gateway = Mock()
        gateway.call.return_value = ('{"bad":true}', {"total_tokens": 30})
        self.assertTrue(process_one(engine, gateway))
        self.assertEqual(gateway.call.call_count, 1)
        self.assertEqual(gateway.call.call_args.kwargs["max_output_tokens"], 16384)
        self.assertEqual(gateway.call.call_args.kwargs["timeout_seconds"], 150)
        params = connection.scalar.call_args.args[1]
        self.assertIn("30", params["usage"])
        self.assertEqual(params["error"], "ANSWER_INVALID")


class AnswerHttpTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from backend.main import create_app
        from backend.core.config import Settings
        self.app = create_app(Settings(db_password="offline test password"), database=Mock(), limiter=Mock())
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.app.state.auth.me = Mock(return_value={"id": uuid4()})
        self.app.state.references = Mock()
        self.app.state.retrieval = Mock()
        self.app.state.answer_jobs = Mock()
        self.app.state.answers = Mock()
        self.headers = {"Origin": "http://localhost:5173", "X-InterviewFlow-Request": "1",
                        "Idempotency-Key": str(uuid4())}

    def test_reference_authorization_and_json_boundaries(self):
        data = {"title": "资料", "raw_text": "事务", "license_note": "自编", "authorization_ack": True}
        self.assertEqual(self.client.post("/api/v1/references", json=data).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/references", headers=self.headers,
                                         json={**data, "authorization_ack": False}).status_code, 422)
        self.app.state.references.save.return_value = {"id": str(uuid4())}
        self.assertEqual(self.client.post("/api/v1/references", headers=self.headers, json=data).status_code, 201)

    def test_preview_is_not_a_generation_call(self):
        self.app.state.retrieval.preview.return_value = {"can_generate": False, "evidence": []}
        response = self.client.post(f"/api/v1/questions/{uuid4()}/answer-preview", headers=self.headers,
                                    json={"reference_ids": [str(uuid4())]})
        self.assertEqual(response.status_code, 200)
        self.app.state.answer_jobs.create.assert_not_called()

    def test_generation_requires_consent_hash_and_request_key(self):
        payload = {"reference_ids": [str(uuid4())], "preview_hash": "a"*64,
                   "model_config_id": str(uuid4()), "consent": False}
        response = self.client.post(f"/api/v1/questions/{uuid4()}/answer-jobs", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 422)
        self.app.state.answer_jobs.create.assert_not_called()
