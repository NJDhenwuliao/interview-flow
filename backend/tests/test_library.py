import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.core.config import Settings
from backend.main import create_app
from backend.modules.library.schemas import LibraryFilter, QuestionEdit, TermCreate
from backend.modules.sources.schemas import SourceCreate
from backend.modules.sources.service import payload_hash
from backend.evaluation.corpus import build_corpus, dataset_hash
from backend.evaluation.extraction import evaluate


class LibraryContractTests(unittest.TestCase):
    def test_validation_topics_unknown_and_reason(self):
        value = QuestionEdit(row_version=1, title=" 题干 ", question_kind="concept",
                             topic_labels=["SQL", "SQL", " 数据库 "], reason="人工核对")
        self.assertEqual(value.topic_labels, ["SQL", "数据库"])
        self.assertEqual(value.title, "题干")
        for patch in ({"employment": "fulltime"}, {"demo": "unknown"}, {"company_id": "bad"},
                      {"page": 0}, {"owner_user_id": str(uuid4())}, {"search": "\x00"}):
            with self.assertRaises(ValidationError):
                LibraryFilter(**patch)
        for name in ("   ", "\x00"):
            with self.assertRaises(ValidationError):
                TermCreate(name=name, kind="company")

    def test_source_old_idempotency_hash_preserved(self):
        import hashlib
        payload = SourceCreate(title="T", raw_text="B", authorization_ack=True)
        old = {"title": "T", "raw_text": "B", "authorization_ack": True, "is_demo": False}
        digest = hashlib.sha256(json.dumps(old, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(payload_hash(payload), digest)
        self.assertNotEqual(payload_hash(payload.model_copy(update={"allow_duplicate": True})), digest)

    def test_synthetic_dataset_schema_evidence_and_split_integrity(self):
        rows = build_corpus()
        self.assertEqual(len(rows), 24)
        self.assertEqual(len({r["id"] for r in rows}), 24)
        dev = {r["family"] for r in rows if r["split"] == "dev"}
        test = {r["family"] for r in rows if r["split"] == "test"}
        self.assertFalse(dev & test)
        self.assertTrue(all(r["synthetic"] and not r["human_verified"] for r in rows))
        self.assertEqual(dataset_hash(rows), dataset_hash(build_corpus()))

    def test_evaluation_selfcheck_not_a_model_score(self):
        rows = build_corpus()
        result = evaluate(rows, [{"id": r["id"], "result": r["expected"]} for r in rows])
        self.assertEqual(result["questions_strict_text"]["f1"], 1)
        self.assertEqual(result["literal_evidence_pass_rate"], 1)
        self.assertIsNone(result["usage"]["cost"])

    def test_evaluation_missing_invalid_and_hallucinated_field(self):
        rows = build_corpus()[:3]
        output = json.loads(json.dumps(rows[1]["expected"]))
        output["cases"][0]["company"] = {"value": "虚构公司", "evidence": "不存在"}
        result = evaluate(rows, [{"id": rows[0]["id"], "result": {}}, {"id": rows[1]["id"], "result": output}])
        self.assertEqual(result["missing"], 1)
        self.assertEqual(result["invalid_schema"], 1)
        self.assertEqual(result["nonnull_fields_positional"]["filled_when_gold_unknown"], 1)
        self.assertEqual(result["literal_evidence_pass_rate"], 0)
        self.assertLess(result["questions_strict_text"]["recall"], 1)

    def test_evaluation_rejects_duplicate_or_unmatched_ids(self):
        rows = build_corpus()
        for items in ([{"id": "unknown"}], [{"id": rows[0]["id"]}, {"id": rows[0]["id"]}]):
            with self.assertRaises(ValueError):
                evaluate(rows, items)


class LibraryHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Settings(db_password="offline"), database=Mock(), limiter=Mock())
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.app.state.library = Mock()
        self.app.state.auth = Mock()
        self.app.state.auth.me.return_value = {"id": str(uuid4())}
        self.headers = {"Origin": "http://localhost:5173", "X-InterviewFlow-Request": "1", "Idempotency-Key": str(uuid4())}

    def test_query_filters_are_typed_and_unknown_params_rejected(self):
        self.app.state.library.list.return_value = {"items": [], "total": 0, "page": 1, "has_more": False}
        response = self.client.get("/api/v1/questions?employment=unknown&demo=false")
        self.assertEqual(response.status_code, 200)
        filters = self.app.state.library.list.call_args.args[1]
        self.assertFalse(filters.demo)
        self.assertEqual(filters.employment, "unknown")
        self.assertEqual(self.client.get("/api/v1/questions?user_id=forged").status_code, 422)

    def test_edit_requires_version_reason_and_key(self):
        url = f"/api/v1/questions/{uuid4()}"
        body = {"row_version": 1, "title": "题目", "question_kind": "concept", "reason": "核对"}
        self.app.state.library.edit.return_value = {"title": "题目"}
        self.assertEqual(self.client.patch(url, json=body, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.patch(url, json=body | {"reason": ""}, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.patch(url, json=body, headers={k: v for k, v in self.headers.items() if k != "Idempotency-Key"}).status_code, 422)

    def test_duplicate_check_requires_auth_and_csrf(self):
        self.app.state.sources = Mock()
        self.app.state.sources.duplicates.return_value = {"items": []}
        body = {"title": "面经", "raw_text": "测试", "authorization_ack": True}
        self.assertEqual(self.client.post("/api/v1/sources/check-duplicate", json=body).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/sources/check-duplicate", json=body, headers=self.headers).status_code, 200)
