"""Offline gateway/contract/worker/HTTP tests. Never send a paid request."""

import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisError

from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ExtractionResult, validate_evidence
from backend.modules.model_configs.schemas import ModelInput, ModelUpdate
from backend.core.schemas import PaidConsent
from backend.workers.extraction import process_one
from backend.main import create_app
from backend.infrastructure.models.chat_gateway import ENDPOINT, KeyVault, ModelGateway
from backend.infrastructure.redis.task_signal import TaskSignal

SOURCE = "某公司后端一面：解释事务隔离。😀如何排查死锁？"
RESULT = {"is_interview": True, "cases": [{"company": {"value": "某公司", "evidence": "某公司"},
    "rounds": [{"label": {"value": "一面", "evidence": "一面"}, "questions": [
        {"text": "解释事务隔离。", "evidence": "解释事务隔离。", "origin": "directly_asked", "kind": "concept"},
        {"text": "如何排查死锁？", "evidence": "😀如何排查死锁？", "origin": "directly_asked", "kind": "scenario"}]}]}]}


class ExtractionContractTests(unittest.TestCase):
    def test_evidence_unicode_and_hallucination(self):
        result = ExtractionResult.model_validate(RESULT)
        validate_evidence(result, SOURCE)
        with self.assertRaises(ValueError):
            validate_evidence(result, "无对应证据")

    def test_invalid_fields_and_limits(self):
        for patch in ({"is_interview": False}, {"unexpected": "ignored?"},
                      {"reason": "x" * 1001}, {"schema_version": 2}):
            with self.assertRaises(ValidationError):
                ExtractionResult.model_validate(RESULT | patch)
        bad = json.loads(json.dumps(RESULT))
        bad["cases"][0]["company"]["evidence"] = ""
        with self.assertRaises(ValidationError):
            ExtractionResult.model_validate(bad)
        bad["cases"][0]["company"] = {"value": None, "evidence": "公司"}
        with self.assertRaises(ValidationError):
            ExtractionResult.model_validate(bad)

    def test_paid_consent_and_secret_contract(self):
        with self.assertRaises(ValidationError):
            PaidConsent(consent=False)
        for secret in ("white space", "中文密码ABCDEFG", "abc\x00defgh"):
            with self.assertRaises(ValidationError):
                ModelInput(name="test", api_key=secret)
        self.assertIsNone(ModelUpdate(name="test", row_version=1).api_key)
        value = ModelInput(name="test", api_key="offline-secret")
        self.assertNotIn("offline-secret", repr(value))

    def test_key_encryption_and_wrong_master(self):
        vault = KeyVault(Fernet.generate_key().decode())
        encrypted = vault.encrypt("offline-secret")
        self.assertNotIn("offline-secret", encrypted)
        self.assertEqual(vault.decrypt(encrypted), "offline-secret")
        for other in (KeyVault(None), KeyVault("invalid"), KeyVault(Fernet.generate_key().decode())):
            with self.assertRaises(ApiError):
                other.decrypt(encrypted)

    def test_gateway_fixed_address_and_bounded_success(self):
        vault = KeyVault(Fernet.generate_key().decode())
        def handler(request):
            self.assertEqual(str(request.url), ENDPOINT)
            payload = json.loads(request.content)
            self.assertEqual(payload["max_tokens"], 6000)
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertIn("source_text", payload["messages"][1]["content"])
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps(RESULT)}}], "usage": {"total_tokens": 10, "untrusted": "secret"}})
        gateway = ModelGateway(vault, httpx.MockTransport(handler))
        result, usage = gateway.extract({"provider": "deepseek", "model": "deepseek-chat",
                                        "key_ciphertext": vault.encrypt("offline-secret")}, SOURCE)
        self.assertTrue(result.is_interview)
        self.assertEqual(usage["total_tokens"], 10)
        self.assertNotIn("untrusted", usage)

    def test_gateway_errors_sanitized_without_retry(self):
        vault = KeyVault(Fernet.generate_key().decode())
        config = {"provider": "deepseek", "model": "deepseek-chat", "key_ciphertext": vault.encrypt("offline-secret")}
        cases = [
            (httpx.Response(401, text="sensitive-provider-error"), "MODEL_AUTH_FAILED"),
            (httpx.Response(302, headers={"location": "http://127.0.0.1"}), "MODEL_REQUEST_FAILED"),
            (httpx.Response(200, text="not json"), "MODEL_INVALID_RESPONSE"),
            (httpx.Response(200, content=b"x" * 262145), "MODEL_RESPONSE_LIMIT"),
            (httpx.Response(200, json={"choices": [None]}), "MODEL_INVALID_RESPONSE"),
            (httpx.Response(200, json={"choices": [{"finish_reason": "length"}]}), "MODEL_OUTPUT_TRUNCATED"),
        ]
        for response, code in cases:
            handler = Mock(return_value=response)
            with self.assertRaises(ApiError) as raised:
                ModelGateway(vault, httpx.MockTransport(handler)).probe(config)
            self.assertEqual(raised.exception.code, code)
            self.assertNotIn("sensitive", raised.exception.message)
            self.assertEqual(handler.call_count, 1)
        handler = Mock(side_effect=httpx.ReadTimeout("private-key"))
        with self.assertRaises(ApiError) as raised:
            ModelGateway(vault, httpx.MockTransport(handler)).probe(config)
        self.assertEqual(raised.exception.code, "MODEL_OUTCOME_UNKNOWN")
        self.assertEqual(handler.call_count, 1)

    def test_invalid_extraction_not_accepted(self):
        vault = KeyVault(Fernet.generate_key().decode())
        gateway = ModelGateway(vault)
        gateway.call = Mock(return_value=('{"is_interview":true,"cases":[{"company":{"value":"A","evidence":"invented"}}]}', {}))
        with self.assertRaises(ApiError) as raised:
            gateway.extract({}, SOURCE)
        self.assertEqual(raised.exception.code, "EXTRACTION_INVALID_EVIDENCE")

    def test_signal_failure_is_disposable(self):
        signal = TaskSignal(Settings())
        self.addCleanup(signal.close)
        signal.client = Mock()
        signal.client.set.side_effect = RedisError("offline")
        signal.client.delete.side_effect = RedisError("offline")
        signal.wake()
        self.assertFalse(signal.pending())

    def test_worker_finishes_failure_without_retry(self):
        engine = Mock()
        connection = Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        connection.scalar.side_effect = [{"id": str(uuid4()), "lease_token": str(uuid4()), "raw_text": SOURCE}, True]
        gateway = Mock()
        gateway.extract.side_effect = ApiError(504, "MODEL_OUTCOME_UNKNOWN", "safe")
        self.assertTrue(process_one(engine, gateway))
        self.assertEqual(gateway.extract.call_count, 1)
        self.assertEqual(connection.scalar.call_args.args[1]["error"], "MODEL_OUTCOME_UNKNOWN")


class ExtractionHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(Settings(db_password="offline", model_encryption_key=Fernet.generate_key().decode()),
                              database=Mock(), limiter=Mock())
        self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.app.state.auth = Mock()
        self.app.state.auth.me.return_value = {"id": str(uuid4())}
        self.app.state.models = Mock()
        self.app.state.extractions = Mock()
        self.headers = {"Origin": "http://localhost:5173", "X-InterviewFlow-Request": "1"}

    def test_default_shortcuts_require_csrf_and_only_accept_a_version(self):
        for path, module in (("model-configs", "routes"), ("embedding-configs", "embedding_routes")):
            with self.subTest(path=path), unittest.mock.patch(
                    f"backend.modules.model_configs.{module}.select_default") as select:
                config_id = uuid4()
                url = f"/api/v1/{path}/{config_id}/default"
                self.assertEqual(self.client.post(url, json={"row_version": 1}).status_code, 403)
                for body in ({}, {"row_version": 0}, {"row_version": 1, "api_key": "offline-only-key"}):
                    self.assertEqual(self.client.post(url, json=body, headers=self.headers).status_code, 422)
                select.assert_not_called()
                select.return_value = {"id": str(config_id), "row_version": 2, "is_default": True}
                response = self.client.post(url, json={"row_version": 1}, headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()["is_default"])
                self.assertEqual(select.call_args.args[2:], (config_id, 1))
                select.side_effect = ApiError(409, "VERSION_CONFLICT", "请刷新列表后重试")
                self.assertEqual(self.client.post(url, json={"row_version": 1}, headers=self.headers).status_code, 409)
        self.app.state.models.probe.assert_not_called()

    def test_paid_probe_requires_explicit_consent(self):
        url = f"/api/v1/model-configs/{uuid4()}/probe"
        for body in ({}, {"consent": False}):
            self.assertEqual(self.client.post(url, json=body, headers=self.headers).status_code, 422)
        self.app.state.models.probe.assert_not_called()
        self.app.state.models.probe.return_value = {"ok": True}
        self.assertEqual(self.client.post(url, json={"consent": True}, headers=self.headers).status_code, 200)
        self.app.state.models.probe.assert_called_once()

    def test_probe_limits_are_per_account_and_rejection_never_calls_model(self):
        user_id = self.app.state.auth.me.return_value["id"]
        url = f"/api/v1/model-configs/{uuid4()}/probe"
        self.app.state.models.probe.return_value = {"ok": True}
        self.assertEqual(self.client.post(url, json={"consent": True}, headers=self.headers).status_code, 200)
        self.assertEqual(self.app.state.rates.check.call_args_list, [
            unittest.mock.call("model-probe", user_id, 10, 60),
            unittest.mock.call("model-probe-day", user_id, 100, 86400),
        ])
        for seconds, side_effect in [
            ("42", ApiError(429, "RATE_LIMITED", "rate", {"Retry-After": "42"})),
            ("3600", [None, ApiError(429, "RATE_LIMITED", "rate", {"Retry-After": "3600"})]),
        ]:
            with self.subTest(seconds=seconds):
                self.app.state.models.probe.reset_mock()
                self.app.state.rates.check.side_effect = side_effect
                response = self.client.post(url, json={"consent": True}, headers=self.headers)
                self.assertEqual(response.status_code, 429)
                self.assertEqual(response.headers["Retry-After"], seconds)
                self.assertIn(f"{seconds} 秒", response.json()["error"]["message"])
                self.assertIn("未调用供应商", response.json()["error"]["message"])
                self.app.state.models.probe.assert_not_called()
        self.app.state.rates.check.side_effect = ApiError(503, "RATE_SERVICE_UNAVAILABLE", "安全校验服务暂不可用")
        response = self.client.post(url, json={"consent": True}, headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "RATE_SERVICE_UNAVAILABLE")
        self.app.state.models.probe.assert_not_called()

    def test_job_creation_requires_idempotency_and_csrf(self):
        url = f"/api/v1/sources/{uuid4()}/extractions"
        body = {"consent": True, "source_row_version": 1, "model_config_id": str(uuid4())}
        self.assertEqual(self.client.post(url, json=body, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.post(url, json=body).status_code, 403)
        self.app.state.extractions.create.return_value = {"id": str(uuid4())}
        response = self.client.post(url, json=body, headers=self.headers | {"Idempotency-Key": str(uuid4())})
        self.assertEqual(response.status_code, 202)

    def test_review_conflict_and_secret_validation_not_echoed(self):
        self.app.state.extractions.review.side_effect = ApiError(409, "VERSION_CONFLICT", "safe conflict")
        response = self.client.post(f"/api/v1/extractions/{uuid4()}/review", headers=self.headers,
                                   json={"row_version": 1, "action": "approve", "result": RESULT})
        self.assertEqual(response.status_code, 409)
        response = self.client.post("/api/v1/model-configs", headers=self.headers,
                                   json={"name": "x", "api_key": "invalid secret key"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("invalid secret key", response.text)
