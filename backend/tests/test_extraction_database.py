"""Opt-in integration: rollback-only fixtures on migrated PostgreSQL, no model calls."""

import json
import os
import unittest
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend.core.config import Settings
from backend.infrastructure.database.session import HEAD
from backend.infrastructure.database.migration_config import database_url
from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ExtractionCreate, ExtractionResult, ReviewInput
from backend.modules.model_configs.schemas import ModelInput, ModelUpdate
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.modules.auth.schemas import RegisterInput
from backend.modules.sources.schemas import SourceCreate, SourceUpdate
from backend.modules.auth.service import AuthService
from backend.modules.sources.service import SourceService
from backend.modules.model_configs.service import ModelService
from backend.modules.extraction.service import ExtractionService
from backend.tests.test_private_workspace import RollbackDatabase
from backend.tests.test_extraction import RESULT, SOURCE


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class ExtractionDatabaseTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine(database_url(), hide_parameters=True)
        self.addCleanup(engine.dispose)
        self.c = engine.connect()
        self.addCleanup(self.c.close)
        tx = self.c.begin()
        self.addCleanup(tx.rollback)
        self.assertEqual(self.c.scalar(text("SELECT version_num FROM public.alembic_version")), HEAD)
        self.db = RollbackDatabase(self.c)
        auth = AuthService(self.db, Settings())
        self.a, self.ta, _ = auth.register(RegisterInput(email=f"{uuid4()}@example.test",
            display_name="测试 A", password="offline test password"), None)
        self.b, self.tb, _ = auth.register(RegisterInput(email=f"{uuid4()}@example.test",
            display_name="测试 B", password="offline test password"), None)
        self.sources = SourceService(self.db)
        self.models = ModelService(self.db, ModelGateway(KeyVault(Fernet.generate_key().decode())))
        self.jobs = ExtractionService(self.db)
        self.source = self.sources.create(self.ta, SourceCreate(title="演示面经", raw_text=SOURCE,
            is_demo=True, authorization_ack=True), uuid4())
        self.model = self.models.save(self.ta, ModelInput(name="离线模型", api_key="offline-only-key", is_default=True))

    def create(self, key=None):
        return self.jobs.create(self.ta, self.source["id"], ExtractionCreate(consent=True,
            model_config_id=self.model["id"], source_row_version=self.source["row_version"]), key or uuid4())["id"]

    def worker(self, statement, params=None):
        with self.c.begin_nested():
            self.c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            result = self.c.scalar(text(statement), params or {})
            self.c.execute(text("RESET ROLE"))
            return result

    def finish(self, job, result=None):
        return self.worker("SELECT app.finish_extraction(:id,:lease,CAST(:result AS jsonb),'{}',NULL)",
            {"id": job["id"], "lease": job["lease_token"], "result": json.dumps(result or RESULT)})

    def ready(self):
        jid = self.create()
        claim = self.worker("SELECT app.claim_extraction()")
        self.assertEqual(claim["id"], str(jid))
        self.assertTrue(self.finish(claim))
        return self.jobs.detail(self.ta, jid)

    def assert_status(self, status, fn):
        with self.assertRaises(ApiError) as raised:
            fn()
        self.assertEqual(raised.exception.status, status)

    def test_models_private_masked_and_cas(self):
        self.assertNotIn("key_ciphertext", self.model)
        self.assertEqual(self.models.list(self.tb), [])
        self.assert_status(404, lambda: self.models.remove(self.tb, self.model["id"], self.model["row_version"]))
        self.models.save(self.ta, ModelUpdate(name="更名", row_version=self.model["row_version"]), self.model["id"])
        self.assert_status(409, lambda: self.models.save(self.ta,
            ModelUpdate(name="旧草稿", row_version=self.model["row_version"]), self.model["id"]))

    def test_custom_chat_config_is_private_and_worker_receives_endpoint(self):
        custom = self.models.save(self.ta, ModelInput(
            name="我的模型", provider="openai_compatible",
            base_url="https://api.example.com/v1", model="chosen-chat-model",
            api_key="offline-only-key"))
        self.assertEqual(custom["base_url"], "https://api.example.com/v1")
        self.assertNotIn("key_ciphertext", custom)
        self.assertEqual(self.models.list(self.tb), [])
        self.model = custom
        jid = self.create()
        claimed = self.worker("SELECT app.claim_extraction()")
        self.assertEqual(claimed["id"], str(jid))
        self.assertEqual(claimed["base_url"], "https://api.example.com/v1")
        self.assertEqual(claimed["model"], "chosen-chat-model")

    def test_job_idempotency_and_worker_boundary(self):
        key = uuid4()
        jid = self.create(key)
        self.assertEqual(jid, self.create(key))
        self.assertEqual(self.jobs.list(self.tb)["items"], [])
        self.assert_status(404, lambda: self.jobs.detail(self.tb, jid))
        with self.assertRaises(DBAPIError):
            self.worker("SELECT count(*) FROM app.model_configs")
        with self.db.authenticated(self.ta) as (c, _):
            with self.assertRaises(DBAPIError):
                with c.begin_nested():
                    c.execute(text("SELECT app.claim_extraction()"))
        claim = self.worker("SELECT app.claim_extraction()")
        self.assertIsNone(self.worker("SELECT app.claim_extraction()"))
        self.assertTrue(self.finish(claim))
        self.assertFalse(self.finish(claim))

    def test_publish_atomic_idempotent_and_source_deletion(self):
        job = self.ready()
        payload = ReviewInput(row_version=job["row_version"], action="approve", result=ExtractionResult.model_validate(RESULT))
        self.jobs.review(self.ta, job["id"], payload)
        self.jobs.review(self.ta, job["id"], payload)
        questions = self.jobs.questions(self.ta, 1, "")["items"]
        self.assertEqual(len(questions), 2)
        self.assertTrue(all(q["is_demo"] for q in questions))
        self.assertEqual(self.jobs.questions(self.tb, 1, "")["items"], [])
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.review_decisions WHERE extraction_job_id=:id"),
                                      {"id": job["id"]}), 1)
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        self.assert_status(404, lambda: self.jobs.detail(self.ta, job["id"]))
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("SELECT app.extraction_budget()"))["daily"], 1)

    def test_draft_conflict_and_evidence_failure_rollback(self):
        job = self.ready()
        value = ExtractionResult.model_validate(RESULT)
        payload = ReviewInput(row_version=job["row_version"], action="draft", result=value)
        self.jobs.review(self.ta, job["id"], payload)
        self.assert_status(409, lambda: self.jobs.review(self.ta, job["id"], payload))
        current = self.jobs.detail(self.ta, job["id"])
        value.cases[0].rounds[0].questions[0].evidence = "不存在的证据"
        self.assert_status(422, lambda: self.jobs.review(self.ta, job["id"],
            ReviewInput(row_version=current["row_version"], action="approve", result=value)))
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        self.assertEqual(self.jobs.detail(self.ta, job["id"])["status"], "awaiting_review")

    def test_source_update_blocks_publish_but_allows_rejection(self):
        job = self.ready()
        self.sources.update(self.ta, self.source["id"], SourceUpdate(title="新原文",
            raw_text=SOURCE + "补充", row_version=self.source["row_version"]), uuid4())
        result = ExtractionResult.model_validate(RESULT)
        self.assert_status(409, lambda: self.jobs.review(self.ta, job["id"],
            ReviewInput(row_version=job["row_version"], action="approve", result=result)))
        self.jobs.review(self.ta, job["id"], ReviewInput(row_version=job["row_version"], action="reject", result=result))
        self.assertEqual(self.jobs.detail(self.ta, job["id"])["status"], "rejected")

    def test_cancel_and_expired_lease_discard_results(self):
        jid = self.create()
        claim = self.worker("SELECT app.claim_extraction()")
        current = self.jobs.detail(self.ta, jid)
        self.jobs.cancel(self.ta, jid, current["row_version"])
        self.assertFalse(self.finish(claim))
        jid = self.create()
        claim = self.worker("SELECT app.claim_extraction()")
        self.c.execute(text("UPDATE app.extraction_jobs SET lease_until=now()-interval '1 minute' WHERE id=:id"), {"id": jid})
        self.assertIsNone(self.worker("SELECT app.claim_extraction()"))
        self.assertFalse(self.finish(claim))
        self.assertEqual(self.jobs.detail(self.ta, jid)["error_code"], "MODEL_OUTCOME_UNKNOWN")

    def test_changed_config_never_calls_model(self):
        jid = self.create()
        self.models.remove(self.ta, self.model["id"], self.model["row_version"])
        self.assertTrue(self.worker("SELECT app.claim_extraction()")["skipped"])
        self.assertEqual(self.jobs.detail(self.ta, jid)["error_code"], "SOURCE_OR_CONFIG_CHANGED")

    def test_published_questions_hidden_after_source_revision(self):
        job = self.ready()
        self.jobs.review(self.ta, job["id"], ReviewInput(row_version=job["row_version"],
            action="approve", result=ExtractionResult.model_validate(RESULT)))
        self.assertEqual(len(self.jobs.questions(self.ta, 1, "")["items"]), 2)
        self.sources.update(self.ta, self.source["id"], SourceUpdate(title="修改版",
            raw_text=SOURCE + "更新", row_version=self.source["row_version"]), uuid4())
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        self.assertTrue(self.jobs.detail(self.ta, job["id"])["stale"])

    def test_source_deleted_during_execution_discards_output(self):
        jid = self.create()
        claim = self.worker("SELECT app.claim_extraction()")
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.assertTrue(self.finish(claim))
        self.assertIsNone(self.c.scalar(text("SELECT model_result FROM app.extraction_jobs WHERE id=:id"), {"id": jid}))
        self.assertEqual(self.c.scalar(text("SELECT status FROM app.extraction_jobs WHERE id=:id"), {"id": jid}), "failed")

    def test_approval_is_not_available_to_other_user(self):
        job = self.ready()
        self.assert_status(404, lambda: self.jobs.review(self.tb, job["id"],
            ReviewInput(row_version=job["row_version"], action="approve", result=ExtractionResult.model_validate(RESULT))))
        self.assertEqual(self.jobs.detail(self.ta, job["id"])["status"], "awaiting_review")

    def test_deleted_sources_do_not_reset_daily_budget(self):
        for _ in range(30):
            jid = self.create()
            job = self.jobs.detail(self.ta, jid)
            self.jobs.cancel(self.ta, jid, job["row_version"])
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        self.source = self.sources.create(self.ta, SourceCreate(title="另一个原文", raw_text=SOURCE,
            is_demo=True, authorization_ack=True), uuid4())
        self.assert_status(429, self.create)
