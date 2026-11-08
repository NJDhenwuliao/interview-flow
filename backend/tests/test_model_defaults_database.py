"""Rollback-only default selection checks on the isolated synthetic PostgreSQL."""
import os
import unittest

from sqlalchemy import text

from backend.modules.model_configs.defaults import select_default
from backend.modules.model_configs.schemas import ModelInput, ModelUpdate
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput
from backend.modules.model_configs.embedding_service import EmbeddingConfigService
from backend.tests import test_extraction_database as fixtures


@unittest.skipUnless(os.getenv("INTERVIEWFLOW_DB_TEST") == "1", "Opt-in real PostgreSQL tests")
class ModelDefaultsDatabaseTests(unittest.TestCase):
    setUp = fixtures.ExtractionDatabaseTests.setUp
    assert_status = fixtures.ExtractionDatabaseTests.assert_status

    def test_each_purpose_switches_exclusively_and_preserves_credentials(self):
        for purpose in ("chat", "answer", "vision"):
            with self.subTest(purpose=purpose):
                first = self.model if purpose == "chat" else self.models.save(self.ta,
                    ModelInput(name=purpose, purpose=purpose, provider="openai_compatible", api_key="offline-first-key", is_default=True))
                second = self.models.save(self.ta, ModelInput(name="备选", purpose=purpose, provider="openai_compatible",
                    api_key="offline-second-key", is_default=False))
                before = self.c.execute(text("SELECT * FROM app.model_configs WHERE id=:id"),
                    {"id": second["id"]}).mappings().one()
                changed = select_default(self.db, self.ta, second["id"], second["row_version"])
                self.assertEqual(changed["row_version"], second["row_version"] + 1)
                after = self.c.execute(text("SELECT * FROM app.model_configs WHERE id=:id"),
                    {"id": second["id"]}).mappings().one()
                for key in before:
                    if key not in ("row_version", "is_default", "updated_at"):
                        self.assertEqual(before[key], after[key], key)
                defaults = [r["id"] for r in self.models.list(self.ta) if r["purpose"] == purpose and r["is_default"]]
                self.assertEqual(defaults, [second["id"]])
                self.assertEqual(select_default(self.db, self.ta, second["id"], changed["row_version"]), changed)
                self.assert_status(409, lambda: select_default(self.db, self.ta, second["id"], second["row_version"]))
                self.assertFalse(next(r for r in self.models.list(self.ta) if r["id"] == first["id"])["is_default"])
        self.assertEqual(sum(r["is_default"] for r in self.models.list(self.ta)), 3)

    def test_other_user_disabled_and_deleted_models_cannot_be_selected(self):
        self.assert_status(404, lambda: select_default(self.db, self.tb, self.model["id"], self.model["row_version"]))
        other = self.models.save(self.tb, ModelInput(name="其他用户默认", api_key="offline-only-key", is_default=True))
        updated = self.models.save(self.ta, ModelUpdate(name="停用", row_version=self.model["row_version"],
            enabled=False, is_default=False), self.model["id"])
        self.assert_status(422, lambda: select_default(self.db, self.ta, updated["id"], updated["row_version"]))
        self.models.remove(self.ta, updated["id"], updated["row_version"])
        self.assert_status(404, lambda: select_default(self.db, self.ta, updated["id"], updated["row_version"]))
        self.assertTrue(next(r for r in self.models.list(self.tb) if r["id"] == other["id"])["is_default"])

    def test_embedding_switch_does_not_change_space_or_chat_default(self):
        service = EmbeddingConfigService(self.db, self.models.gateway)
        first = service.save(self.ta, EmbeddingConfigInput(name="原向量模型", api_key="offline-only-key", is_default=True))
        second = service.save(self.ta, EmbeddingConfigInput(name="备选向量模型", api_key="offline-only-key", is_default=False))
        self.assert_status(404, lambda: select_default(self.db, self.tb, second["id"], second["row_version"], embedding=True))
        before = self.c.execute(text("SELECT * FROM app.embedding_configs WHERE id=:id"), {"id": second["id"]}).mappings().one()
        changed = select_default(self.db, self.ta, second["id"], second["row_version"], embedding=True)
        after = self.c.execute(text("SELECT * FROM app.embedding_configs WHERE id=:id"), {"id": second["id"]}).mappings().one()
        for key in before:
            if key not in ("row_version", "is_default", "updated_at"):
                self.assertEqual(before[key], after[key], key)
        self.assertEqual([r["id"] for r in service.list(self.ta) if r["is_default"]], [second["id"]])
        self.assertEqual(select_default(self.db, self.ta, second["id"], changed["row_version"], embedding=True), changed)
        self.assert_status(409, lambda: select_default(self.db, self.ta, second["id"], second["row_version"], embedding=True))
        self.assertTrue(next(r for r in self.models.list(self.ta) if r["id"] == self.model["id"])["is_default"])
