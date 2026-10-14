import json
import math
import unittest
from unittest.mock import Mock

from cryptography.fernet import Fernet
import httpx
from pydantic import ValidationError

from backend.infrastructure.models.embedding_gateway import EmbeddingGateway, SILICONFLOW
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput
from backend.core.errors import ApiError
from backend.infrastructure.models.chat_gateway import KeyVault
from backend.modules.retrieval.schemas import RetrievalPreviewCreate, FixedAnswerCreate
from backend.modules.retrieval.service import rank_candidates
from uuid import uuid4


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.vault = KeyVault(Fernet.generate_key().decode())
        self.config = {"provider": SILICONFLOW.provider, "model": SILICONFLOW.model,
                       "key_ciphertext": self.vault.encrypt("offline-test-key")}

    def response(self, count=1):
        return {"model": SILICONFLOW.model, "object": "list", "usage": {"total_tokens": 3},
                "data": [{"index": i, "embedding": [1.0] * 1024} for i in reversed(range(count))]}

    def gateway(self, value=None, status=200):
        return EmbeddingGateway(self.vault, httpx.MockTransport(lambda _: httpx.Response(status, json=value)))

    def test_request_is_fixed_and_results_are_reordered_normalized(self):
        def handle(request):
            self.assertEqual(str(request.url), SILICONFLOW.endpoint)
            payload = json.loads(request.content)
            self.assertEqual(payload["input"], ["资料", "问题"])
            self.assertEqual(payload["dimensions"], 1024)
            self.assertEqual(payload["encoding_format"], "float")
            return httpx.Response(200, json=self.response(2))
        vectors, usage = EmbeddingGateway(self.vault, httpx.MockTransport(handle)).embed(self.config, ["资料", "问题"])
        self.assertAlmostEqual(math.sqrt(sum(n*n for n in vectors[0])), 1)
        self.assertEqual(usage["total_tokens"], 3)

    def test_response_dimensions_and_numbers_are_strict(self):
        for vector in ([0.0]*1024, [True]*1024, [1.0]*512, [float("nan")]*1024,
                       [float("inf")]*1024, ["1"]*1024):
            response = self.response()
            response["data"][0]["embedding"] = vector
            transport = httpx.MockTransport(lambda _, value=response: httpx.Response(200, content=json.dumps(value)))
            with self.subTest(vector_type=str(vector[0])):
                with self.assertRaises(ApiError) as error:
                    EmbeddingGateway(self.vault, transport).embed(self.config, ["资料"])
                self.assertEqual(error.exception.code, "EMBEDDING_INVALID_RESPONSE")

    def test_duplicate_index_wrong_model_and_missing_rows_rejected(self):
        values = [self.response(2), self.response(), self.response()]
        values[0]["data"][0]["index"] = values[0]["data"][1]["index"]
        values[1]["model"] = "different-model"
        values[2]["data"] = []
        for value in values:
            with self.assertRaises(ApiError):
                self.gateway(value).embed(self.config, ["x", "y"] if len(value["data"]) == 2 else ["x"])

    def test_timeout_does_not_retry_or_leak_inputs(self):
        transport = Mock(side_effect=httpx.ReadTimeout("secret response"))
        with self.assertRaises(ApiError) as error:
            EmbeddingGateway(self.vault, httpx.MockTransport(transport)).embed(self.config, ["private text"])
        self.assertEqual(error.exception.code, "EMBEDDING_OUTCOME_UNKNOWN")
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(transport.call_count, 1)

    def test_limits_and_redirect_are_closed(self):
        transport = Mock()
        gateway = EmbeddingGateway(self.vault, httpx.MockTransport(transport))
        for inputs in ([], [""] , ["a"]*5, ["中"*4001], ["\ud800"]):
            with self.assertRaises(ApiError):
                gateway.embed(self.config, inputs)
        transport.assert_not_called()
        with self.assertRaises(ApiError):
            self.gateway(status=302).embed(self.config, ["资料"])

    def test_schema_consent_and_configuration_purposes(self):
        for consent in (1, "true", False):
            with self.assertRaises(ValidationError):
                FixedAnswerCreate(preview_id=uuid4(), preview_hash="a"*64, model_config_id=uuid4(),
                                  model_config_version=1, consent=consent)
        with self.assertRaises(ValidationError):
            RetrievalPreviewCreate(reference_ids=[uuid4()], strategy="vector")
        with self.assertRaises(ValidationError):
            EmbeddingConfigInput(name="bad", api_key="offline-key", base_url="http://localhost")
        with self.assertRaises(ValidationError):
            EmbeddingConfigInput(name="\ud800", api_key="offline-key")

    def test_rrf_dedup_and_bounds(self):
        rows = [{"chunk_id": str(i), "document_version_id": "v", "ordinal": i,
                 "content_hash": str(i), "body": "文"*1800, "score": 10-i} for i in range(10)]
        candidates = {"keyword": rows, "vector": list(reversed(rows))}
        result = rank_candidates(candidates, "hybrid")
        self.assertEqual(len(result), 6)
        self.assertEqual(result, rank_candidates(candidates, "hybrid"))
        duplicate = {**rows[0], "chunk_id": "duplicate"}
        self.assertEqual(len(rank_candidates({"keyword": [rows[0], duplicate]}, "keyword")), 1)

    def test_worker_prioritizes_preview_and_keyword_never_calls_provider(self):
        from backend.workers.retrieval import process_one
        connection, engine, gateway = Mock(), Mock(), Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        connection.scalar.side_effect = [
            {"id": "p", "lease_token": "lease", "strategy": "keyword", "title": "事务"},
            {"keyword": [], "vector": []}, True,
        ]
        self.assertTrue(process_one(engine, gateway))
        gateway.embed.assert_not_called()
        self.assertNotIn("claim_embedding", str(connection.scalar.call_args_list))

    def test_worker_does_not_retry_failed_paid_batch(self):
        from backend.workers.retrieval import process_one
        connection, engine, gateway = Mock(), Mock(), Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        connection.scalar.side_effect = [None, {"id": "j", "lease_token": "lease", "items": [{"body": "片段"}]}, True]
        gateway.embed.side_effect = ApiError(504, "EMBEDDING_OUTCOME_UNKNOWN", "结果未知")
        self.assertTrue(process_one(engine, gateway))
        self.assertEqual(gateway.embed.call_count, 1)
        self.assertEqual(connection.scalar.call_args.args[1]["error"], "EMBEDDING_OUTCOME_UNKNOWN")


class RetrievalHttpTests(unittest.TestCase):
    def setUp(self):
        from backend.tests import test_answers
        test_answers.AnswerHttpTests.setUp(self)
        self.app.state.embedding_configs = Mock()
        self.app.state.retrieval_previews = Mock()

    def test_answer_payload_cannot_mix_legacy_and_fixed_inputs(self):
        payload = {"preview_id": str(uuid4()), "preview_hash": "a"*64, "model_config_id": str(uuid4()),
                   "model_config_version": 1, "consent": True, "reference_ids": [str(uuid4())]}
        response = self.client.post(f"/api/v1/questions/{uuid4()}/answer-jobs", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 422)
        self.app.state.answer_jobs.create.assert_not_called()

    def test_embedding_credentials_are_not_echoed_on_validation_errors(self):
        response = self.client.post("/api/v1/embedding-configs", headers=self.headers,
                                    json={"name": "测试", "api_key": "offline-secret-key", "base_url": "http://127.0.0.1"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("offline-secret-key", response.text)
        self.app.state.embedding_configs.save.assert_not_called()

    def test_paid_preview_requires_boolean_consent_and_idempotency_key(self):
        payload = {"reference_ids": [str(uuid4())], "strategy": "vector",
                   "embedding_config_id": str(uuid4()), "config_version": 1, "consent": 1}
        response = self.client.post(f"/api/v1/questions/{uuid4()}/retrieval-previews", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 422)
        self.app.state.retrieval_previews.create.assert_not_called()
