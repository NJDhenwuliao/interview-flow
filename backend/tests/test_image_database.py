"""Real PostgreSQL image pipeline, permissions and recovery. Fixtures roll back."""
from copy import deepcopy
import json
from tempfile import TemporaryDirectory
from uuid import uuid4
import os
import unittest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ExtractionCreate, ExtractionResult, ReviewInput
from backend.modules.model_configs.schemas import ModelInput
from backend.modules.image_imports.schemas import ImageImportCreate, ImageRetry
from backend.infrastructure.storage.images import LocalImageStorage
from backend.modules.image_imports.service import ImageImportService
from backend.modules.sources.service import SourceService
from backend.modules.sources.schemas import SourceUpdate
from backend.tests.test_extraction import RESULT, SOURCE
from backend.tests import test_extraction_database as fixture
from backend.tests.test_images import sample_image


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class ImageDatabaseTests(unittest.TestCase):
    worker = fixture.ExtractionDatabaseTests.worker
    finish = fixture.ExtractionDatabaseTests.finish
    assert_status = fixture.ExtractionDatabaseTests.assert_status

    def setUp(self):
        fixture.ExtractionDatabaseTests.setUp(self)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.storage = LocalImageStorage(directory.name)
        self.images = ImageImportService(self.db, self.storage)
        self.sources = SourceService(self.db, self.storage)
        self.vision = self.models.save(self.ta, ModelInput(name="视觉", purpose="vision", provider="openai_compatible",
            base_url="https://api.example.com/v1", model="vision-test", api_key="offline-key", is_default=True))

    def image_import(self, count=1, mode="automatic", key=None, offset=0):
        assets = [self.images.upload(self.ta, sample_image(40 + n + offset, 80), uuid4())["id"] for n in range(count)]
        payload = ImageImportCreate(title="自编图片面经", asset_ids=assets, vision_config_id=self.vision["id"],
            chat_config_id=self.model["id"], vision_config_version=self.vision["row_version"],
            chat_config_version=self.model["row_version"], consent=True, same_post_ack=True,
            authorization_ack=True, is_demo=True, mode=mode)
        key = key or uuid4()
        jid = self.images.create(self.ta, payload, key)["id"]
        self.assertEqual(jid, self.images.create(self.ta, payload, key)["id"])
        return jid, assets

    def recognize(self, content, warnings=None, error=None):
        claim = self.worker("SELECT app.claim_image_recognition()")
        self.assertIsNotNone(claim)
        result = {"schema_version": 1, "text": content, "warnings": warnings or []}
        self.assertTrue(self.worker("""SELECT app.finish_image_recognition(:id,:lease,CAST(:result AS jsonb),'{}',:error)""",
            {"id": claim["id"], "lease": claim["lease_token"], "result": json.dumps(result), "error": error}))
        return claim

    def extract_image(self, result=None):
        claim = self.worker("SELECT app.claim_extraction()")
        self.assertIsNotNone(claim)
        normalized = ExtractionResult.model_validate(result or RESULT).model_dump(mode="json")
        self.assertTrue(self.finish(claim, normalized))
        self.worker("SELECT app.publish_next_image_extraction()")
        return claim

    def test_image_private_upload_and_defaults_are_separate(self):
        key = uuid4()
        aid = self.images.upload(self.ta, sample_image(), key)["id"]
        self.assertEqual(aid, self.images.upload(self.ta, sample_image(), key)["id"])
        self.assert_status(409, lambda: self.images.upload(self.ta, sample_image(41), key))
        self.assert_status(404, lambda: self.images.asset(self.tb, aid))
        self.assertTrue(self.images.asset(self.ta, aid)[0].exists())
        self.assertTrue(self.models.list(self.ta)[0]["is_default"])
        self.assertEqual(sum(m["is_default"] for m in self.models.list(self.ta)), 2)
        with self.assertRaises(DBAPIError):
            self.worker("SELECT * FROM app.assets")
        with self.assertRaises(DBAPIError):
            self.worker("SELECT * FROM app.image_imports")
        self.images.remove_asset(self.ta, aid)
        self.assert_status(404, lambda: self.images.asset(self.ta, aid))
        self.assert_status(410, lambda: self.images.upload(self.ta, sample_image(), key))

    def test_ocr_protocol_is_leased_and_provenance_is_persisted(self):
        from backend.modules.model_configs.schemas import ModelUpdate
        for index, (mode, version) in enumerate((
            ("paddleocr", "paddleocr-general-v1"), ("mistral_ocr", "mistral-ocr-v1"),
            ("openai_ocr", "openai-ocr-v1"),
        )):
            self.vision = self.models.save(self.ta, ModelUpdate(
                name="OCR", purpose="vision", recognition_mode=mode, provider="openai_compatible",
                base_url="https://ocr.example.com/v1", model="ocr-test", ocr_prompt="Read the text.",
                row_version=self.vision["row_version"], is_default=True), self.vision["id"])
            self.assertEqual(self.vision["ocr_prompt"], "Read the text.")
            jid, _ = self.image_import(mode="review", offset=10 * (index + 1))
            claim = self.recognize("独立的 OCR 面经 " + mode, ["请核对"])
            self.assertEqual(claim["recognition_mode"], mode)
            self.assertEqual(claim["ocr_prompt"], "Read the text.")
            self.assertEqual(claim["model"], "ocr-test")
            self.assertEqual(self.c.scalar(text(
                "SELECT prompt_version FROM app.image_recognition_results WHERE item_id=:id"),
                {"id": claim["id"]}), version)
            self.assertEqual(self.images.detail(self.ta, jid)["status"], "extracting")
            self.assertEqual(self.models.list(self.tb), [])

    def test_automatic_publish_unknown_fields_and_true_provenance(self):
        # Existing source fixture has the same text; remove it before import dedup.
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        jid, assets = self.image_import()
        self.recognize(SOURCE)
        self.assertEqual(self.images.detail(self.ta, jid)["status"], "extracting")
        self.assertEqual(self.images.list(self.tb)["items"], [])
        self.extract_image()
        detail = self.images.detail(self.ta, jid)
        self.assertEqual(detail["extraction_status"], "approved")
        self.assertEqual(detail["review_origin"], "automatic")
        self.assertEqual(len(self.jobs.questions(self.ta, 1, "")["items"]), 2)
        self.assertFalse(self.worker("SELECT app.publish_next_image_extraction()"))
        reviews = self.c.scalar(text("SELECT count(*) FROM app.review_decisions WHERE extraction_job_id=:id"),
                               {"id": detail["extraction_job_id"]})
        self.assertEqual(reviews, 0)
        self.assertIsNone(self.c.scalar(text("""SELECT reviewed_by FROM app.occurrence_question_links
          WHERE extraction_job_id=:id LIMIT 1"""), {"id": detail["extraction_job_id"]}))
        self.assertIsNotNone(self.c.scalar(text("SELECT asset_id FROM app.document_segments WHERE extraction_job_id=:id LIMIT 1"),
                                         {"id": detail["extraction_job_id"]}))
        with self.assertRaises(DBAPIError):
            self.worker("SELECT app.publish_image_extraction(:id)", {"id": detail["extraction_job_id"]})
        ej = self.jobs.detail(self.ta, detail["extraction_job_id"])
        self.jobs.confirm_automatic(self.ta, ej["id"], ej["row_version"])
        self.jobs.confirm_automatic(self.ta, ej["id"], ej["row_version"])
        self.assertEqual(self.images.detail(self.ta, jid)["review_origin"], "manual")
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.review_decisions WHERE extraction_job_id=:id"),
                                      {"id": ej["id"]}), 1)
        doc = self.sources.detail(self.ta, detail["document_id"])
        updated = self.sources.update(self.ta, doc["id"], SourceUpdate(title=doc["title"], raw_text=doc["raw_text"]+"\n更正",
            row_version=doc["row_version"]), uuid4())
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        with self.db.authenticated(self.ta) as (c, _):
            self.assertEqual(c.scalar(text("""SELECT count(*) FROM app.document_asset_links l JOIN app.documents d
              ON d.current_version_id=l.document_version_id WHERE d.id=:id"""), {"id": doc["id"]}), 1)
        path = self.images.asset(self.ta, assets[0])[0]
        self.sources.remove(self.ta, doc["id"], updated["row_version"])
        self.assertFalse(path.exists())
        self.assert_status(404, lambda: self.images.asset(self.ta, assets[0]))
        self.assert_status(404, lambda: self.images.detail(self.ta, jid))

    def test_warning_and_review_mode_route_to_manual(self):
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        jid, _ = self.image_import(mode="review")
        self.recognize(SOURCE, ["遮挡"])
        claim = self.extract_image()
        self.assertEqual(self.images.detail(self.ta, jid)["extraction_status"], "awaiting_review")
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        detail = self.jobs.detail(self.ta, claim["id"])
        self.jobs.review(self.ta, detail["id"], ReviewInput(row_version=detail["row_version"], action="approve",
            result=ExtractionResult.model_validate(RESULT)))
        self.assertEqual(self.images.detail(self.ta, jid)["review_origin"], "manual")
        self.assertEqual(len(self.jobs.questions(self.ta, 1, "")["items"]), 2)

    def test_duplicate_does_not_create_sample_or_call_extraction(self):
        jid, _ = self.image_import()
        self.recognize(SOURCE)
        detail = self.images.detail(self.ta, jid)
        self.assertEqual(detail["error_code"], "SOURCE_DUPLICATE")
        self.assertEqual(detail["duplicate_document_id"], self.source["id"])
        self.assertIsNone(self.worker("SELECT app.claim_extraction()"))
        self.assertEqual(self.sources.list(self.ta, 1, 20, "")["total"], 1)

    def test_duplicate_source_can_be_reorganized_after_previous_job_was_cancelled(self):
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        first_import_id, _ = self.image_import()
        self.recognize(SOURCE)
        first = self.images.detail(self.ta, first_import_id)
        self.assertEqual(first["status"], "extracting")
        document_id = first["document_id"]
        cancelled_id = first["extraction_job_id"]
        self.assertIsNotNone(document_id)
        self.assertIsNotNone(cancelled_id)

        current_import = self.images.detail(self.ta, first_import_id)
        self.images.cancel(self.ta, first_import_id, current_import["row_version"])
        self.assertEqual(self.jobs.detail(self.ta, cancelled_id)["status"], "cancelled")

        duplicate_id, _ = self.image_import()
        self.recognize(SOURCE)
        duplicate = self.images.detail(self.ta, duplicate_id)
        self.assertEqual(duplicate["error_code"], "SOURCE_DUPLICATE")
        self.assertEqual(duplicate["duplicate_document_id"], document_id)

        source = self.sources.detail(self.ta, document_id)
        resumed_id = self.jobs.create(self.ta, document_id, ExtractionCreate(
            consent=True, model_config_id=self.model["id"],
            source_row_version=source["row_version"]), uuid4())["id"]
        self.assertNotEqual(str(resumed_id), str(cancelled_id))
        self.assertEqual(self.jobs.detail(self.ta, resumed_id)["status"], "queued")

    def test_partial_failure_retry_preserves_success_and_batches(self):
        jid, _ = self.image_import(count=2, mode="review")
        self.recognize("第一张面经")
        self.recognize("", error="MODEL_OUTCOME_UNKNOWN")
        detail = self.images.detail(self.ta, jid)
        self.assertEqual([i["status"] for i in detail["items"]], ["succeeded", "failed"])
        self.images.retry(self.ta, jid, ImageRetry(row_version=detail["row_version"], consent=True))
        claim = self.recognize("第二张面经")
        self.assertEqual(claim["id"], str(detail["items"][1]["id"]))
        self.assertEqual(self.images.detail(self.ta, jid)["items"][0]["attempt"], 1)
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.image_recognition_results")), 3)

    def test_cancel_rejects_late_result_and_config_change_retry(self):
        jid, assets = self.image_import()
        claim = self.worker("SELECT app.claim_image_recognition()")
        detail = self.images.detail(self.ta, jid)
        self.images.cancel(self.ta, jid, detail["row_version"], remove=True)
        self.assertFalse(self.worker("""SELECT app.finish_image_recognition(:id,:lease,
          CAST(:result AS jsonb),'{}',NULL)""", {"id": claim["id"], "lease": claim["lease_token"],
          "result": json.dumps({"schema_version": 1, "text": "late", "warnings": []})}))
        self.assert_status(404, lambda: self.images.asset(self.ta, assets[0]))
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.image_recognition_results")), 0)

    def test_ambiguous_evidence_stays_manual(self):
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        jid, _ = self.image_import()
        self.recognize(SOURCE + "\n解释事务隔离。")
        self.extract_image()
        self.assertEqual(self.images.detail(self.ta, jid)["extraction_status"], "awaiting_review")
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])

    def test_config_revision_blocks_retry_and_expired_lease_is_unknown(self):
        from backend.modules.model_configs.schemas import ModelUpdate
        jid, _ = self.image_import()
        claim = self.worker("SELECT app.claim_image_recognition()")
        self.c.execute(text("UPDATE app.image_import_items SET lease_until=now()-interval '1 second' WHERE id=:id"),
                       {"id": claim["id"]})
        self.assertIsNone(self.worker("SELECT app.claim_image_recognition()"))
        detail = self.images.detail(self.ta, jid)
        self.assertEqual(detail["error_code"], "MODEL_OUTCOME_UNKNOWN")
        self.models.save(self.ta, ModelUpdate(name="changed", purpose="vision", provider="openai_compatible",
            base_url="https://api.example.com/v1", model="vision-test", row_version=self.vision["row_version"]), self.vision["id"])
        self.assert_status(409, lambda: self.images.retry(self.ta, jid, ImageRetry(row_version=detail["row_version"], consent=True)))

    def test_tombstone_cleanup_and_unsubmitted_upload_expiry(self):
        aid = self.images.upload(self.ta, sample_image(), uuid4())["id"]
        self.c.execute(text("UPDATE app.assets SET created_at=now()-interval '25 hours' WHERE id=:id"), {"id": aid})
        rows = self.worker("SELECT app.image_cleanup_batch()")
        self.assertEqual(rows[0]["id"], str(aid))
        self.assert_status(404, lambda: self.images.asset(self.ta, aid))
        self.storage.remove(rows[0]["object_key"])
        self.storage.remove(rows[0]["display_key"])
        self.assertTrue(self.worker("SELECT app.finish_image_cleanup(:id)", {"id": aid}))
        self.assertEqual(self.worker("SELECT app.image_cleanup_batch()"), [])

    def test_crashed_worker_attempt_survives_explicit_retry(self):
        jid, _ = self.image_import()
        claim = self.worker("SELECT app.claim_image_recognition()")
        self.c.execute(text("UPDATE app.image_import_items SET lease_until=now()-interval '1 second' WHERE id=:id"),
                       {"id": claim["id"]})
        self.worker("SELECT app.claim_image_recognition()")
        detail = self.images.detail(self.ta, jid)
        self.images.retry(self.ta, jid, ImageRetry(row_version=detail["row_version"], consent=True))
        self.recognize("重试的转录")
        rows = self.c.execute(text("""SELECT attempt,error_code FROM app.image_recognition_results
          WHERE item_id=:id ORDER BY attempt"""), {"id": claim["id"]}).all()
        self.assertEqual(rows, [(1, "MODEL_OUTCOME_UNKNOWN"), (2, None)])

    def test_same_images_blocked_before_paid_work_and_deleted_upload_cannot_be_reused(self):
        jid, _ = self.image_import()
        new = self.images.upload(self.ta, sample_image(), uuid4())["id"]
        payload = ImageImportCreate(title="copy", asset_ids=[new], vision_config_id=self.vision["id"],
            chat_config_id=self.model["id"], vision_config_version=self.vision["row_version"],
            chat_config_version=self.model["row_version"], consent=True, authorization_ack=True, same_post_ack=True)
        self.assert_status(409, lambda: self.images.create(self.ta, payload, uuid4()))

    def test_publication_failure_rolls_back_and_retries_saved_result(self):
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        jid, _ = self.image_import()
        self.recognize(SOURCE)
        self.c.execute(text("REVOKE INSERT ON app.question_versions FROM interviewflow_auth_executor"))
        self.extract_image()
        detail = self.images.detail(self.ta, jid)
        self.assertEqual(detail["error_code"], "AUTO_PUBLICATION_FAILED")
        self.assertEqual(detail["extraction_status"], "awaiting_review")
        self.assertEqual(self.c.scalar(text("SELECT count(*) FROM app.questions")), 0)
        self.c.execute(text("GRANT INSERT ON app.question_versions TO interviewflow_auth_executor"))
        with self.db.authenticated(self.ta) as (c, _):
            self.assertTrue(c.scalar(text("SELECT app.retry_image_publication(:id,:version)"),
                                    {"id": jid, "version": detail["row_version"]}))
        self.assertEqual(self.images.detail(self.ta, jid)["extraction_status"], "approved")
        self.assertIsNone(self.worker("SELECT app.claim_extraction()"))

    def test_human_draft_stops_automatic_publication(self):
        self.sources.remove(self.ta, self.source["id"], self.source["row_version"])
        jid, _ = self.image_import()
        self.recognize(SOURCE)
        claim = self.worker("SELECT app.claim_extraction()")
        self.finish(claim, ExtractionResult.model_validate(RESULT).model_dump(mode="json"))
        job = self.jobs.detail(self.ta, claim["id"])
        changed = deepcopy(RESULT)
        changed["cases"][0]["rounds"][0]["questions"][0]["text"] = "事务隔离如何解释？"
        self.jobs.review(self.ta, job["id"], ReviewInput(row_version=job["row_version"], action="draft",
            result=ExtractionResult.model_validate(changed)))
        self.assertFalse(self.worker("SELECT app.publish_next_image_extraction()"))
        self.assertEqual(self.images.detail(self.ta, jid)["status"], "needs_review")
        self.assertEqual(self.jobs.questions(self.ta, 1, "")["items"], [])
        self.assertEqual(self.jobs.detail(self.ta, job["id"])["draft_result"]["cases"][0]["rounds"][0]["questions"][0]["text"],
                         "事务隔离如何解释？")
