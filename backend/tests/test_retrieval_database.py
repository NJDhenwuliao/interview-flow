import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.tests import test_answers_database as fixtures
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput, EmbeddingConfigUpdate
from backend.modules.retrieval.embedding_schemas import EmbeddingJobCreate
from backend.modules.references.schemas import ReferenceUpdate
from backend.modules.retrieval.schemas import RetrievalPreviewCreate, FixedAnswerCreate
from backend.modules.model_configs.embedding_service import EmbeddingConfigService
from backend.modules.retrieval.embedding_jobs import EmbeddingJobService
from backend.modules.retrieval.previews import RetrievalPreviewService
from backend.modules.retrieval.service import rank_candidates
from backend.modules.references.service import digest


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class RetrievalDatabaseTests(unittest.TestCase):
    create = fixtures.AnswerDatabaseTests.create
    worker = fixtures.AnswerDatabaseTests.worker
    finish = fixtures.AnswerDatabaseTests.finish
    ready = fixtures.AnswerDatabaseTests.ready
    assert_status = fixtures.AnswerDatabaseTests.assert_status
    published = fixtures.AnswerDatabaseTests.published

    def setUp(self):
        fixtures.AnswerDatabaseTests.setUp(self)
        self.ec = EmbeddingConfigService(self.db, EmbeddingGateway(self.models.gateway.vault))
        self.ej = EmbeddingJobService(self.db)
        self.ps = RetrievalPreviewService(self.db)
        self.embedding = self.ec.save(self.ta, EmbeddingConfigInput(name="离线索引", api_key="offline-test-key"))

    def index(self):
        payload = EmbeddingJobCreate(embedding_config_id=self.embedding["id"], config_version=1,
                                    source_row_version=self.ref["row_version"], consent=True)
        jid = self.ej.create(self.ta, self.ref["id"], payload, uuid4())["id"]
        job = self.worker("SELECT app.claim_embedding()")
        self.assertEqual(job["id"], str(jid))
        return jid, job

    def finish_index(self, job):
        return self.worker("SELECT app.finish_embedding(:id,:lease,CAST(:vectors AS jsonb),'{}',NULL)",
                           {"id": job["id"], "lease": job["lease_token"],
                            "vectors": json.dumps([[1.0]+[0.0]*1023 for _ in job["items"]])})

    def preview(self, strategy="keyword", fallback=False):
        fields = {} if strategy == "keyword" else {
            "embedding_config_id": self.embedding["id"], "config_version": 1, "consent": True}
        payload = RetrievalPreviewCreate(reference_ids=[self.ref["id"]], strategy=strategy,
                                         allow_keyword_fallback=fallback, **fields)
        key = uuid4()
        pid = self.ps.create(self.ta, self.qid, payload, key)["id"]
        self.assertEqual(self.ps.create(self.ta, self.qid, payload, key)["id"], pid)
        job = self.worker("SELECT app.claim_preview()")
        self.assertEqual(job["id"], str(pid))
        candidates = self.worker("SELECT app.preview_candidates(:id,:lease,:vector)",
                                 {"id": pid, "lease": job["lease_token"],
                                  "vector": json.dumps([1.0]+[0.0]*1023) if job["strategy"] != "keyword" else None})
        evidence = [{k: item[k] for k in ("chunk_id", "content_hash", "score")}
                    for item in rank_candidates(candidates, job["strategy"])]
        self.assertTrue(self.worker("SELECT app.finish_preview(:id,:lease,CAST(:e AS jsonb),:hash,'{}',NULL)",
                                    {"id": pid, "lease": job["lease_token"], "e": json.dumps(evidence), "hash": digest(evidence)}))
        return self.ps.detail(self.ta, pid)

    def test_configuration_is_separate_private_encrypted_and_cas(self):
        self.assertNotIn("key_ciphertext", self.embedding)
        self.assertEqual(self.ec.list(self.tb), [])
        self.assertEqual(len(self.models.list(self.ta)), 1)
        self.ec.save(self.ta, EmbeddingConfigUpdate(name="修改", row_version=1), self.embedding["id"])
        self.assert_status(409, lambda: self.ec.save(self.ta, EmbeddingConfigUpdate(name="旧草稿", row_version=1), self.embedding["id"]))
        with self.assertRaises(DBAPIError):
            self.worker("SELECT key_ciphertext FROM app.embedding_configs")

    def test_custom_embedding_space_is_isolated_and_dimension_bound(self):
        custom = self.ec.save(self.ta, EmbeddingConfigInput(
            name="不同空间", provider="openai_compatible", base_url="https://api.example.com/v1",
            model="my-embedding-model", dimensions=3, request_dimensions=False,
            api_key="offline-test-key"))
        self.assertEqual(custom["dimensions"], 3)
        self.assertNotEqual(custom["embedding_space_id"], self.embedding["embedding_space_id"])
        other = self.ec.save(self.ta, EmbeddingConfigInput(
            name="第二配置", provider="openai_compatible", base_url="https://another.example.com/v1",
            model="my-embedding-model", dimensions=3, api_key="offline-test-key"))
        self.assertNotEqual(other["embedding_space_id"], custom["embedding_space_id"])
        self.assertEqual(self.ec.list(self.tb), [])
        with self.db.authenticated(self.tb) as (c, _):
            self.assertIsNone(c.scalar(text("SELECT id FROM app.embedding_spaces WHERE id=:id"),
                                       {"id": custom["embedding_space_id"]}))
        self.assert_status(409, lambda: self.ec.save(self.ta, EmbeddingConfigUpdate(
            name="更改维度", provider="openai_compatible", base_url="https://api.example.com/v1",
            model="my-embedding-model", dimensions=4, request_dimensions=False,
            row_version=1), custom["id"]))
        self.embedding = custom
        jid, claim = self.index()
        self.assertEqual(claim["base_url"], "https://api.example.com/v1")
        self.assertEqual(claim["dimensions"], 3)
        self.assertFalse(claim["request_dimensions"])
        self.assertTrue(self.worker("SELECT app.finish_embedding(:id,:lease,CAST(:v AS jsonb),'{}',NULL)",
                                    {"id": jid, "lease": claim["lease_token"],
                                     "v": json.dumps([[1.0, 0.0, 0.0] for _ in claim["items"]])}))
        with self.db.authenticated(self.ta) as (c, _):
            row = c.execute(text("SELECT dimensions FROM app.embedding_spaces WHERE id=:id"),
                            {"id": custom["embedding_space_id"]}).scalar_one()
            self.assertEqual(row, 3)
        while self.ej.detail(self.ta, jid)["status"] == "queued":
            claimed = self.worker("SELECT app.claim_embedding()")
            self.assertTrue(self.worker("SELECT app.finish_embedding(:id,:lease,CAST(:v AS jsonb),'{}',NULL)",
                                        {"id": jid, "lease": claimed["lease_token"],
                                         "v": json.dumps([[1.0, 0.0, 0.0] for _ in claimed["items"]])}))
        self.assertEqual(self.ej.detail(self.ta, jid)["status"], "succeeded")
        preview = self.ps.create(self.ta, self.qid, RetrievalPreviewCreate(
            reference_ids=[self.ref["id"]], strategy="vector", embedding_config_id=custom["id"],
            config_version=1, consent=True), uuid4())["id"]
        claimed = self.worker("SELECT app.claim_preview()")
        self.assertEqual(claimed["base_url"], "https://api.example.com/v1")
        self.assertEqual(claimed["dimensions"], 3)
        with self.assertRaises(DBAPIError):
            self.worker("SELECT app.preview_candidates(:id,:lease,:vector)",
                        {"id": preview, "lease": claimed["lease_token"], "vector": "[1,0]"})
        candidates = self.worker("SELECT app.preview_candidates(:id,:lease,:vector)",
                                 {"id": preview, "lease": claimed["lease_token"], "vector": "[1,0,0]"})
        self.assertTrue(candidates["vector"])

    def test_index_publishes_atomically_and_worker_cannot_read_tables(self):
        jid, job = self.index()
        self.assertEqual(self.ej.status(self.ta, self.ref["id"])["indexes"], [])
        self.assertTrue(self.finish_index(job))
        self.assertFalse(self.finish_index(job))
        self.assertEqual(self.ej.detail(self.ta, jid)["status"], "succeeded")
        self.assertTrue(self.ej.status(self.ta, self.ref["id"])["indexes"][0]["current_version"])
        self.assert_status(404, lambda: self.ej.detail(self.tb, jid))
        with self.assertRaises(DBAPIError):
            self.worker("SELECT * FROM app.chunk_embeddings")
        with self.db.authenticated(self.ta) as (c, _):
            with self.assertRaises(DBAPIError):
                with c.begin_nested():
                    c.execute(text("UPDATE app.retrieval_indexes SET state='active'"))

    def test_index_cancellation_and_source_changes_reject_late_result(self):
        jid, job = self.index()
        current = self.ej.detail(self.ta, jid)
        self.ej.cancel(self.ta, jid, current["row_version"])
        self.assertFalse(self.finish_index(job))
        _, job = self.index()
        self.refs.save(self.ta, ReferenceUpdate(**self.ref_input.model_dump(), row_version=self.ref["row_version"]),
                       uuid4(), self.ref["id"])
        self.assertFalse(self.finish_index(job))
        self.assertEqual(self.ej.detail(self.ta, job["id"])["status"], "invalidated")

    def test_keyword_snapshot_feeds_answer_without_reretrieval(self):
        preview = self.preview()
        self.assertTrue(preview["can_generate"])
        payload = FixedAnswerCreate(preview_id=preview["id"], preview_hash=preview["preview_hash"],
                                    model_config_id=self.model["id"], model_config_version=1, consent=True)
        key = uuid4()
        with patch("backend.modules.answers.jobs.preview", side_effect=AssertionError("must not reretrieve")):
            jid = self.answer_jobs.create(self.ta, self.qid, payload, key)["id"]
            self.c.execute(text("UPDATE app.retrieval_previews SET expires_at=now()-interval '1 minute' WHERE id=:id"),
                           {"id": preview["id"]})
            self.assertEqual(self.answer_jobs.create(self.ta, self.qid, payload, key)["id"], jid)
        self.assert_status(409, lambda: self.answer_jobs.create(self.ta, self.qid, payload, uuid4()))
        self.assert_status(404, lambda: self.ps.detail(self.tb, preview["id"]))

    def test_vector_and_hybrid_use_ready_indexes(self):
        _, job = self.index()
        self.finish_index(job)
        for strategy in ("vector", "hybrid"):
            result = self.preview(strategy)
            self.assertEqual(result["effective_strategy"], strategy)
            self.assertTrue(result["can_generate"])
            self.assertNotIn("embedding", result["evidence"][0])

    def test_hybrid_fallback_is_explicit_and_does_not_call_embedding(self):
        result = self.preview("hybrid", True)
        self.assertEqual(result["effective_strategy"], "keyword")
        self.assertEqual(result["fallback_reason"], "INDEX_NOT_READY")
        self.assert_status(409, lambda: self.ps.create(self.ta, self.qid, RetrievalPreviewCreate(
            reference_ids=[self.ref["id"]], strategy="vector", embedding_config_id=self.embedding["id"],
            config_version=1, consent=True), uuid4()))

    def test_deleted_source_hides_preview_and_old_vectors(self):
        _, job = self.index()
        self.finish_index(job)
        result = self.preview("hybrid")
        self.refs.remove(self.ta, self.ref["id"], self.ref["row_version"])
        self.assert_status(410, lambda: self.ps.detail(self.ta, result["id"]))
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.retrieval_preview_evidence")), 0)
            self.assertEqual(c.scalar(text("SELECT count(*) FROM app.chunk_embeddings")), 0)

    def test_unknown_outcome_is_not_automatically_retried(self):
        jid, job = self.index()
        self.c.execute(text("UPDATE app.embedding_jobs SET lease_until=now()-interval '1 second' WHERE id=:id"), {"id": jid})
        self.assertIsNone(self.worker("SELECT app.claim_embedding()"))
        self.assertEqual(self.ej.detail(self.ta, jid)["error_code"], "EMBEDDING_OUTCOME_UNKNOWN")
        self.assertFalse(self.finish_index(job))

    def test_multiple_batches_only_activate_complete_index_and_retry_reuses_saved_chunks(self):
        # Enough blocks to require more than one remote batch.
        body = "\n\n".join(f"第{i}段事务："+"测试材料"*300 for i in range(7))
        self.ref = self.refs.save(self.ta, ReferenceUpdate(
            **{**self.ref_input.model_dump(), "raw_text": body}, row_version=self.ref["row_version"]), uuid4(), self.ref["id"])
        jid, job = self.index()
        self.assertEqual(len(job["items"]), 4)
        first_ids = {part["chunk_id"] for part in job["items"]}
        self.finish_index(job)
        self.assertEqual(self.ej.detail(self.ta, jid)["status"], "queued")
        self.assertEqual(self.ej.status(self.ta, self.ref["id"])["indexes"], [])
        second = self.worker("SELECT app.claim_embedding()")
        self.worker("SELECT app.finish_embedding(:id,:lease,'[]','{}','EMBEDDING_OUTCOME_UNKNOWN')",
                    {"id": second["id"], "lease": second["lease_token"]})
        retry_id, retry = self.index()
        self.assertTrue(first_ids.isdisjoint(part["chunk_id"] for part in retry["items"]))
        self.finish_index(retry)
        while self.ej.detail(self.ta, retry_id)["status"] == "queued":
            self.finish_index(self.worker("SELECT app.claim_embedding()"))
        self.assertEqual(self.ej.detail(self.ta, retry_id)["status"], "succeeded")

    def test_config_rotation_invalidates_pending_batch(self):
        jid, job = self.index()
        self.ec.save(self.ta, EmbeddingConfigUpdate(name="已更换", row_version=1, api_key="another-offline-key"), self.embedding["id"])
        self.assertFalse(self.finish_index(job))
        self.assertEqual(self.ej.detail(self.ta, jid)["status"], "invalidated")

    def test_foreign_chunk_and_wrong_dimension_cannot_enter_index(self):
        jid, job = self.index()
        with self.assertRaises(DBAPIError):
            self.worker("SELECT app.finish_embedding(:id,:lease,CAST(:v AS jsonb),'{}',NULL)",
                        {"id": jid, "lease": job["lease_token"], "v": json.dumps([[1.0]]*len(job["items"]))})
        self.assertEqual(self.ej.detail(self.ta, jid)["status"], "running")
        self.finish_index(job)

    def test_updated_source_prevents_using_old_active_index(self):
        _, job = self.index()
        self.finish_index(job)
        self.ref = self.refs.save(self.ta, ReferenceUpdate(
            **self.ref_input.model_dump(), row_version=self.ref["row_version"]), uuid4(), self.ref["id"])
        status = self.ej.status(self.ta, self.ref["id"])
        self.assertFalse(status["indexes"][0]["current_version"])
        fallback = self.preview("hybrid", True)
        self.assertEqual(fallback["effective_strategy"], "keyword")

    def test_existing_preview_survives_new_index_generation(self):
        _, job = self.index()
        self.finish_index(job)
        preview = self.preview("vector")
        _, job = self.index()  # All chunks are reused, no extra remote request.
        self.assertEqual(job["items"], [])
        self.finish_index(job)
        self.assertEqual(self.ps.detail(self.ta, preview["id"])["preview_hash"], preview["preview_hash"])

    def test_failed_preview_is_not_requeued_and_has_no_evidence(self):
        _, job = self.index()
        self.finish_index(job)
        pid = self.ps.create(self.ta, self.qid, RetrievalPreviewCreate(reference_ids=[self.ref["id"]],
            strategy="vector", embedding_config_id=self.embedding["id"], config_version=1, consent=True), uuid4())["id"]
        claim = self.worker("SELECT app.claim_preview()")
        self.worker("SELECT app.finish_preview(:id,:lease,'[]',NULL,'{}','EMBEDDING_OUTCOME_UNKNOWN')",
                    {"id": pid, "lease": claim["lease_token"]})
        result = self.ps.detail(self.ta, pid)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["can_generate"])
        self.assertEqual(result["evidence"], [])
        self.assertIsNone(self.worker("SELECT app.claim_preview()"))

    def test_database_rejects_forged_fixed_preview_hash(self):
        preview = self.preview()
        with self.db.authenticated(self.ta) as (c, who):
            with self.assertRaises(DBAPIError):
                with c.begin_nested():
                    c.execute(text("""INSERT INTO app.answer_generation_jobs(workspace_id,owner_user_id,question_id,
                      question_version_id,model_config_id,config_version,provider,model,client_request_id,
                      payload_hash,preview_hash,prompt_version,retrieval_version,retrieval_preview_id)
                      VALUES(:w,:u,:q,:qv,:m,1,'deepseek','deepseek-chat',:key,'x',:hash,'answer_v1','reference_rrf_v1',:p)"""),
                      {"w": who["workspace_id"], "u": who["user_id"], "q": self.qid,
                       "qv": preview["question_version_id"], "m": self.model["id"], "key": uuid4(),
                       "hash": "0"*64, "p": preview["id"]})
