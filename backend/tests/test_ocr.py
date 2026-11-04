"""Offline OCR protocol tests: no provider requests or real credentials."""
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import httpx
from cryptography.fernet import Fernet
from pydantic import ValidationError

from backend.core.errors import ApiError
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.infrastructure.storage.images import LocalImageStorage
from backend.modules.model_configs.schemas import ModelInput
from backend.tests.test_images import sample_image


class OcrTests(unittest.TestCase):
    def setUp(self):
        self.vault = KeyVault(Fernet.generate_key().decode())
        self.config = dict(provider="openai_compatible", purpose="vision",
                           base_url="https://ocr.example.com/v1", model="ocr-test",
                           key_ciphertext=self.vault.encrypt("offline-ocr-key"))

    def test_paddle_uses_dedicated_endpoint_and_full_image_once(self):
        received = []

        def handler(request):
            received.append(request)
            return httpx.Response(200, json={"errorCode": 0, "result": {"ocrResults": [
                {"prunedResult": {"rec_texts": ["1. 事务隔离", "2. 索引"], "rec_scores": [0.99, 0.72]}}]}})

        with TemporaryDirectory() as directory:
            storage = LocalImageStorage(directory)
            image = storage.put(sample_image(120, 6000))
            images = storage.ocr_image(image["display_key"])
            self.assertEqual(len(images), 1)
            result, _ = ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
                self.config | {"recognition_mode": "paddleocr"}, images)
        self.assertEqual(len(received), 1)
        request = received[0]
        self.assertEqual(str(request.url), "https://ocr.example.com/v1/ocr")
        self.assertEqual(request.headers["Authorization"], "Bearer offline-ocr-key")
        body = json.loads(request.content)
        self.assertEqual(body, {"file": images[0][2].split(",", 1)[1], "fileType": 1, "visualize": False})
        self.assertEqual(result.text, "1. 事务隔离\n2. 索引")
        self.assertTrue(result.warnings)

    def test_mistral_uses_image_document_and_preserves_usage(self):
        requests = []

        def handler(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"pages": [{"markdown": "# 面经\n解释事务"}],
                                           "usage_info": {"pages_processed": 1, "doc_size_bytes": 300}})

        result, usage = ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
            self.config | {"recognition_mode": "mistral_ocr"}, [(0, 0, "data:image/jpeg;base64,offline")])
        self.assertEqual(requests, [{"model": "ocr-test", "document": {
            "type": "image_url", "image_url": "data:image/jpeg;base64,offline"}, "include_image_base64": False}])
        self.assertIn("解释事务", result.text)
        self.assertTrue(result.warnings)
        self.assertEqual(usage["pages_processed"], 1)

    def test_openai_ocr_is_the_same_protocol_on_arbitrary_providers_and_models(self):
        content = "# 自编面经\n1. 如何使用事务？\n```sql\nBEGIN;\n```"
        for base_url, model in (("https://api.example.com/v1", "team/ocr-model"),
                                ("https://api.siliconflow.cn/v1", "PaddlePaddle/PaddleOCR-VL-1.5"),
                                ("https://inference.example.org/custom/v2", "another-ocr")):
            with self.subTest(base_url=base_url):
                handler = Mock(return_value=httpx.Response(200, json={"choices": [{
                    "finish_reason": "stop", "message": {"content": content}
                }], "usage": {"total_tokens": 37}}))
                config = self.config | {"recognition_mode": "openai_ocr", "base_url": base_url,
                                        "model": model, "json_mode": True, "ocr_prompt": "Read the text."}
                result, usage = ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
                    config, [(0, 0, "data:image/png;base64,offline")])
                self.assertEqual(result.text, content)
                self.assertTrue(result.warnings)
                self.assertEqual(usage["total_tokens"], 37)
                self.assertEqual(handler.call_count, 1)
                request = handler.call_args.args[0]
                self.assertEqual(str(request.url), base_url + "/chat/completions")
                body = json.loads(request.content)
                self.assertNotIn("response_format", body)
                self.assertEqual(body["temperature"], 0)
                self.assertEqual(body["model"], model)
                self.assertEqual(body["messages"], [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,offline"}},
                    {"type": "text", "text": "Read the text."},
                ]}])

    def test_openai_ocr_failure_keeps_usage_and_never_retries_or_echoes_text(self):
        for content, finish, code in [
            (" ", "stop", "NO_RECOGNIZABLE_TEXT"),
            ("x" * 20001, "stop", "RECOGNITION_TEXT_TOO_LONG"),
            ("private-marker\x00", "stop", "OCR_INVALID_RESPONSE"),
            ("private-marker", "length", "MODEL_INVALID_RESPONSE"),
        ]:
            with self.subTest(code=code):
                handler = Mock(return_value=httpx.Response(200, json={"choices": [{
                    "finish_reason": finish, "message": {"content": content}
                }], "usage": {"total_tokens": 23}}))
                with self.assertRaises(ApiError) as raised:
                    ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
                        self.config | {"recognition_mode": "openai_ocr"},
                        [(0, 0, "data:image/png;base64,offline")])
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(raised.exception.usage["total_tokens"], 23)
                self.assertNotIn("private-marker", raised.exception.message)
                self.assertEqual(handler.call_count, 1)

    def test_openai_ocr_probe_uses_real_transcription_contract(self):
        from io import BytesIO
        import base64
        from PIL import Image
        for mode in ("openai_ocr", "multimodal"):
            requests = []
            def handler(request):
                body = json.loads(request.content)
                requests.append(body)
                message = body["messages"][-1]["content"]
                image_url = next(part["image_url"]["url"] for part in message if part["type"] == "image_url")
                with Image.open(BytesIO(base64.b64decode(image_url.split(",", 1)[1]))) as image:
                    self.assertEqual(image.size, (320, 100))
                content = "OCR TEST 123" if mode == "openai_ocr" else '{"text":"OCR TEST 123","warnings":[]}'
                return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]})
            result = ModelGateway(self.vault, httpx.MockTransport(handler)).probe(
                self.config | {"recognition_mode": mode})
            self.assertTrue(result["ok"])
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0]["max_tokens"], 32)
            if mode == "openai_ocr":
                self.assertEqual(requests[0]["temperature"], 0)
                self.assertNotIn("response_format", requests[0])
                self.assertEqual(requests[0]["messages"][0]["content"][1]["text"], "OCR:")
            else:
                self.assertNotIn("temperature", requests[0])

    def test_openai_ocr_worker_uses_full_image_and_persists_normalized_result(self):
        from backend.workers.extraction import process_image
        engine, connection, storage = Mock(), Mock(), Mock()
        engine.begin.return_value.__enter__ = Mock(return_value=connection)
        engine.begin.return_value.__exit__ = Mock(return_value=False)
        connection.scalar.side_effect = [
            self.config | {"id": "item", "lease_token": "lease", "display_key": "display",
                           "recognition_mode": "openai_ocr", "ocr_prompt": "OCR:"}, True,
        ]
        storage.ocr_image.return_value = [(0, 0, "data:image/png;base64,offline")]
        handler = Mock(return_value=httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": "1. 解释事务"}
        }], "usage": {"total_tokens": 17}}))
        self.assertTrue(process_image(engine, ModelGateway(self.vault, httpx.MockTransport(handler)), storage))
        storage.tiles.assert_not_called()
        params = connection.scalar.call_args.args[1]
        self.assertIsNone(params["error"])
        self.assertEqual(json.loads(params["result"])["text"], "1. 解释事务")
        self.assertEqual(json.loads(params["usage"])["total_tokens"], 17)
        self.assertEqual(handler.call_count, 1)

    def test_dedicated_ocr_probe_checks_text_image_not_color(self):
        from io import BytesIO
        import base64
        from PIL import Image

        def handler(request):
            body = json.loads(request.content)
            with Image.open(BytesIO(base64.b64decode(body["file"]))) as image:
                self.assertEqual(image.size, (320, 100))
                self.assertGreater(len(image.getcolors()), 1)
            return httpx.Response(200, json={"errorCode": 0, "result": {"ocrResults": [
                {"prunedResult": {"rec_texts": ["OCR TEST 123"], "rec_scores": [0.99]}}]}})

        gateway = ModelGateway(self.vault, httpx.MockTransport(handler))
        self.assertTrue(gateway.probe(self.config | {"recognition_mode": "paddleocr"})["ok"])
        failed = ModelGateway(self.vault, httpx.MockTransport(lambda _: httpx.Response(
            200, json={"pages": [{"markdown": "OCR TEST"}]})))
        with self.assertRaises(ApiError) as raised:
            failed.probe(self.config | {"recognition_mode": "mistral_ocr"})
        self.assertEqual(raised.exception.code, "OCR_PROBE_FAILED")

    def test_bad_responses_are_private_bounded_and_never_retried(self):
        cases = [
            ("paddleocr", {"errorCode": 500, "errorMsg": "private-marker"}),
            ("paddleocr", {"errorCode": 0, "result": {"ocrResults": [
                {"prunedResult": {"rec_texts": ["private-marker"], "rec_scores": [float("nan")]}}]}}),
            ("paddleocr", {"errorCode": 0, "result": {"ocrResults": []}}),
            ("mistral_ocr", {"pages": [{"markdown": "x" * 20001}], "usage_info": {"pages_processed": 1}}),
            ("mistral_ocr", {"pages": "private-marker"}),
            ("mistral_ocr", []),
        ]
        for mode, body in cases:
            with self.subTest(mode=mode, body_type=type(body)):
                handler = Mock(return_value=httpx.Response(200, content=json.dumps(body).encode()))
                with self.assertRaises(ApiError) as raised:
                    ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
                        self.config | {"recognition_mode": mode}, [(0, 0, "data:image/png;base64,offline")])
                self.assertEqual(raised.exception.code, "OCR_INVALID_RESPONSE")
                self.assertNotIn("private-marker", str(raised.exception))
                self.assertEqual(handler.call_count, 1)
                if isinstance(body, dict) and body.get("usage_info"):
                    self.assertEqual(raised.exception.usage["pages_processed"], 1)

    def test_timeout_and_empty_text_require_manual_recovery(self):
        for response, code in [
            (httpx.ReadTimeout("private-marker"), "MODEL_OUTCOME_UNKNOWN"),
            (httpx.Response(200, json={"pages": [{"markdown": "  "}]}), "NO_RECOGNIZABLE_TEXT"),
            (httpx.Response(302, headers={"Location": "http://127.0.0.1/private"}), "OCR_REQUEST_FAILED"),
            (httpx.Response(401, text="private-marker"), "MODEL_AUTH_FAILED"),
        ]:
            handler = Mock(side_effect=response) if isinstance(response, Exception) else Mock(return_value=response)
            with self.assertRaises(ApiError) as raised:
                ModelGateway(self.vault, httpx.MockTransport(handler)).transcribe(
                    self.config | {"recognition_mode": "mistral_ocr"}, [(0, 0, "data:image/png;base64,offline")])
            self.assertEqual(raised.exception.code, code)
            self.assertNotIn("private-marker", str(raised.exception))
            self.assertEqual(handler.call_count, 1)

    def test_protocol_and_model_purposes_are_validated(self):
        base = dict(name="OCR", provider="openai_compatible", base_url="https://ocr.example.com/v1",
                    model="test", api_key="offline-key")
        for mode in ("openai_ocr", "paddleocr", "mistral_ocr"):
            self.assertEqual(ModelInput(**base, purpose="vision", recognition_mode=mode).recognition_mode, mode)
            with self.assertRaises(ValidationError):
                ModelInput(**base, purpose="answer", recognition_mode=mode)
        self.assertEqual(ModelInput(**base, purpose="answer").purpose, "answer")
        for instruction in ("", " ", "bad\x00value", "x" * 1001):
            with self.assertRaises(ValidationError):
                ModelInput(**base, purpose="vision", recognition_mode="openai_ocr", ocr_prompt=instruction)
