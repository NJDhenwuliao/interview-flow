"""Offline image, consent, HTTP and multimodal contract tests; no external calls."""
from io import BytesIO
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from uuid import uuid4

from PIL import Image
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError
from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.modules.image_imports.schemas import ImageImportCreate
from backend.infrastructure.storage.images import LocalImageStorage
from backend.main import create_app
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway


def sample_image(width=40, height=80):
    out = BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


class ImageTests(unittest.TestCase):
    def test_decode_private_paths_and_no_silent_resize(self):
        with TemporaryDirectory() as directory:
            storage = LocalImageStorage(directory)
            value = storage.put(sample_image(120, 6000))
            self.assertEqual(value["height"], 6000)
            parts = storage.tiles(value["display_key"])
            self.assertEqual([p[1] for p in parts], [0, 1920, 3840, 5760])
            self.assertTrue(parts[0][2].startswith("data:image/jpeg;base64,"))
            for key in ("../../secret", "foo.jpg", value["object_key"] + "/../"):
                with self.assertRaises(ApiError):
                    storage.path(key)
            for raw in (b"not an image", b"<svg></svg>", b"", b"x" * (10 * 1024**2 + 1)):
                with self.assertRaises(ApiError):
                    storage.put(raw)

    def test_import_requires_explicit_boolean_consent_and_unique_images(self):
        body = dict(title="test", asset_ids=[uuid4()], vision_config_id=uuid4(), chat_config_id=uuid4(),
                    vision_config_version=1, chat_config_version=1,
                    consent=True, authorization_ack=True, same_post_ack=True)
        ImageImportCreate(**body)
        for patch in ({"consent": 1}, {"same_post_ack": "true"}, {"authorization_ack": False},
                      {"asset_ids": body["asset_ids"] * 2}):
            with self.assertRaises(ValidationError):
                ImageImportCreate(**(body | patch))

    def test_vision_gateway_payload_warning_and_invalid_result(self):
        vault = KeyVault(Fernet.generate_key().decode())
        cfg = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
               "model": "vision-test", "key_ciphertext": vault.encrypt("offline-test-key"), "json_mode": False}
        received = []

        def response(req):
            received.append(json.loads(req.content))
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps({"schema_version": 1, "text": "1. 解释事务", "warnings": ["底部被截断"]})}}],
                "usage": {"total_tokens": 12}})
        gateway = ModelGateway(vault, httpx.MockTransport(response))
        result, usage = gateway.transcribe(cfg, [(0, 0, "data:image/png;base64,offline")])
        self.assertEqual(result.warnings, ["底部被截断"])
        self.assertEqual(usage["total_tokens"], 12)
        self.assertNotIn("response_format", received[0])
        self.assertEqual(received[0]["messages"][1]["content"][1]["type"], "image_url")
        bad = ModelGateway(vault, httpx.MockTransport(lambda r: httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"x","unexpected":true}'}}]})))
        with self.assertRaises(ApiError):
            bad.transcribe(cfg, [])

    def test_transcription_accepts_only_a_complete_json_object_or_code_block(self):
        vault = KeyVault(Fernet.generate_key().decode())
        cfg = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
               "model": "vision-test", "key_ciphertext": vault.encrypt("offline-test-key"), "json_mode": False}
        body = json.dumps({"schema_version": 1, "text": "1. HashMap 底层原理\n2. JVM 垃圾回收", "warnings": []},
                          ensure_ascii=False)
        for content in (body, f"```json\n{body}\n```", f"```\n{body}\n```",
                        f" \n```JSON \r\n{body}\r\n```\n "):
            with self.subTest(content=content):
                handler = Mock(return_value=httpx.Response(200, json={"choices": [
                    {"finish_reason": "stop", "message": {"content": content}}], "usage": {"total_tokens": 19}}))
                result, usage = ModelGateway(vault, httpx.MockTransport(handler)).transcribe(cfg, [])
                self.assertEqual(result.text, "1. HashMap 底层原理\n2. JVM 垃圾回收")
                self.assertEqual(result.warnings, [])
                self.assertEqual(usage["total_tokens"], 19)
                self.assertEqual(handler.call_count, 1)

    def test_invalid_transcription_has_safe_diagnostics_usage_and_no_retry(self):
        vault = KeyVault(Fernet.generate_key().decode())
        cfg = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
               "model": "vision-test", "key_ciphertext": vault.encrypt("offline-test-key"), "json_mode": False}
        private = "private-transcript-marker"
        body = json.dumps({"text": private})
        cases = [
            (f"Here is the text:\n{body}", "RECOGNITION_INVALID_JSON"),
            (f"```json\n{body}\n```\nExplanation", "RECOGNITION_INVALID_JSON"),
            (f"```json\n{body}\n```\n```json\n{body}\n```", "RECOGNITION_INVALID_JSON"),
            (f"{body}\n{body}", "RECOGNITION_INVALID_JSON"),
            (f'{{"text":"{private}', "RECOGNITION_INVALID_JSON"),
            (private, "RECOGNITION_INVALID_JSON"),
            (json.dumps({"content": private}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": private, "warnings": "none"}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": private, "warnings": [{"message": private}]}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": private, "extra": private}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": private, "schema_version": 2}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": [private]}), "RECOGNITION_INVALID_FIELDS"),
            (json.dumps({"text": "x" * 20001}), "RECOGNITION_TEXT_TOO_LONG"),
            (json.dumps({"text": " \n\t "}), "NO_RECOGNIZABLE_TEXT"),
        ]
        for content, code in cases:
            with self.subTest(code=code, length=len(content)):
                handler = Mock(return_value=httpx.Response(200, json={"choices": [
                    {"finish_reason": "stop", "message": {"content": content}}], "usage": {"total_tokens": 23}}))
                with self.assertRaises(ApiError) as raised:
                    ModelGateway(vault, httpx.MockTransport(handler)).transcribe(cfg, [])
                self.assertEqual(raised.exception.code, code)
                self.assertNotIn(private, str(raised.exception))
                self.assertEqual(raised.exception.usage["total_tokens"], 23)
                self.assertEqual(handler.call_count, 1)

    def test_worker_persists_safe_transcription_failure_and_usage(self):
        from backend.workers.extraction import process_image
        engine, connection, gateway, storage = Mock(), Mock(), Mock(), Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        job = {"id": str(uuid4()), "lease_token": str(uuid4()), "display_key": "offline-image"}
        connection.scalar.return_value = job
        storage.tiles.return_value = []
        failure = ApiError(502, "RECOGNITION_INVALID_FIELDS", "safe explanation")
        failure.usage = {"total_tokens": 23}
        gateway.transcribe.side_effect = failure
        self.assertTrue(process_image(engine, gateway, storage))
        params = connection.scalar.call_args.args[1]
        self.assertEqual(params["error"], "RECOGNITION_INVALID_FIELDS")
        self.assertIsNone(params["result"])
        self.assertEqual(json.loads(params["usage"]), {"total_tokens": 23})
        gateway.transcribe.assert_called_once_with(job, [])

    def test_multipart_only_on_exact_route_csrf_and_size(self):
        app = create_app(Settings(db_password="offline"), database=Mock(), limiter=Mock())
        with TestClient(app) as client:
            app.state.auth = Mock()
            app.state.auth.me.return_value = {"id": uuid4()}
            app.state.image_imports = Mock()
            app.state.image_imports.upload.return_value = {"id": str(uuid4())}
            headers = {"Origin": "http://localhost:5173", "X-InterviewFlow-Request": "1",
                       "Idempotency-Key": str(uuid4())}
            self.assertEqual(client.post("/api/v1/image-assets", files={"file": ("test.png", sample_image())},
                                         headers=headers).status_code, 201)
            self.assertEqual(client.post("/api/v1/image-assets", files={"file": ("test.png", sample_image())}).status_code, 403)
            self.assertEqual(client.post("/api/v1/sources", files={"file": ("test.png", sample_image())},
                                         headers=headers).status_code, 415)
            self.assertEqual(client.post("/api/v1/image-assets", content=b"x" * (11 * 1024**2 + 1),
                headers=headers | {"Content-Type": "multipart/form-data; boundary=test"}).status_code, 413)
            self.assertEqual(client.post("/api/v1/image-imports", content=b"x" * 131073,
                headers=headers | {"Content-Type": "application/json"}).status_code, 413)
