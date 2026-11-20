"""Offline contract for custom endpoints; never connects to a real provider."""
import json
import socket
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx
from pydantic import ValidationError

from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput
from backend.core.errors import ApiError
from backend.modules.model_configs.schemas import ModelInput
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.infrastructure.models.openai_compatible import endpoint, pinned_request, validate_base_url


class OpenAICompatibleTests(unittest.TestCase):
    def test_unknown_network_outcome_has_safe_latency_phase_and_never_retries(self):
        for error,phase in [(httpx.ReadTimeout,'read_timeout'),(httpx.ConnectTimeout,'connect_timeout'),(httpx.ReadError,'connection_interrupted')]:
            calls=[]
            def handle(request):
                calls.append(1)
                raise error('private error URL or credentials must never be persisted')
            config={'provider':'deepseek','model':'deepseek-chat','key_ciphertext':self.secret}
            with self.assertRaises(ApiError) as raised:
                ModelGateway(self.vault,httpx.MockTransport(handle)).call(config,[],timeout_seconds=150)
            self.assertEqual(raised.exception.code,'MODEL_OUTCOME_UNKNOWN')
            self.assertEqual(raised.exception.usage['failure_kind'],phase)
            self.assertGreaterEqual(raised.exception.usage['latency_ms'],0)
            self.assertNotIn('private',str(raised.exception.usage));self.assertEqual(len(calls),1)
    def test_extended_answer_budget_and_reasoning_usage_without_private_text(self):
        def handle(request):
            self.assertEqual(json.loads(request.content)["max_tokens"], 16384)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
                "content": '{"ok":true}', "reasoning_content": "private"}}], "usage": {
                "completion_tokens": 8000, "completion_tokens_details": {"reasoning_tokens": 4000}}})
        config = {"provider": "openai_compatible", "model": "test", "key_ciphertext": self.secret}
        result, usage = ModelGateway(self.vault, httpx.MockTransport(handle)).call(config, [], max_output_tokens=16384, timeout_seconds=150)
        self.assertEqual(result, '{"ok":true}')
        self.assertEqual(usage["reasoning_tokens"], 4000)
        self.assertEqual(usage["output_token_limit"], 16384)
        self.assertNotIn('private', str(usage))

    def test_legacy_provider_respects_its_smaller_output_window(self):
        def handle(request):
            self.assertEqual(json.loads(request.content)["max_tokens"], 8192)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "ok"}}]})
        config = {"provider": "deepseek", "model": "deepseek-chat", "key_ciphertext": self.secret}
        _, usage = ModelGateway(self.vault, httpx.MockTransport(handle)).call(config, [], max_output_tokens=16384)
        self.assertEqual(usage["output_token_limit"], 8192)

    def test_truncation_is_distinct_and_retains_usage_without_retry(self):
        calls = []
        def handle(request):
            calls.append(request)
            return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": None}}],
                                             "usage": {"completion_tokens": 1600, "total_tokens": 2000}})
        config = {"provider": "openai_compatible", "model": "test", "key_ciphertext": self.secret}
        with self.assertRaises(ApiError) as raised:
            ModelGateway(self.vault, httpx.MockTransport(handle)).call(config, [])
        self.assertEqual(raised.exception.code, "MODEL_OUTPUT_TRUNCATED")
        self.assertEqual(raised.exception.usage["completion_tokens"], 1600)
        self.assertEqual(len(calls), 1)

    def test_compatible_text_parts_are_not_reasoning_content(self):
        handler = lambda _: httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": [{"type": "text", "text": '{"ok":true}'}], "reasoning_content": "private"}}]})
        config = {"provider": "openai_compatible", "model": "test", "key_ciphertext": self.secret}
        result, _ = ModelGateway(self.vault, httpx.MockTransport(handler)).call(config, [])
        self.assertEqual(result, '{"ok":true}')

    def test_nonstream_compatible_missing_finish_marker(self):
        handler = lambda _: httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}}]})
        config = {"provider": "openai_compatible", "model": "test", "key_ciphertext": self.secret}
        result, _ = ModelGateway(self.vault, httpx.MockTransport(handler)).call(config, [])
        self.assertEqual(result, '{"ok":true}')

    def setUp(self):
        self.vault = KeyVault(Fernet.generate_key().decode())
        self.secret = self.vault.encrypt("offline-secret")

    def test_custom_chat_endpoint_payload_and_response(self):
        def handle(request):
            self.assertEqual(str(request.url), "https://api.example.com/v1/chat/completions")
            self.assertEqual(json.loads(request.content)["model"], "my-chat-model")
            self.assertEqual(request.headers["authorization"], "Bearer offline-secret")
            return httpx.Response(200, json={"choices": [
                {"finish_reason": "stop", "message": {"content": '{"ok":true}'}}]})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "my-chat-model", "key_ciphertext": self.secret}
        content, _ = ModelGateway(self.vault, httpx.MockTransport(handle)).call(
            config, [{"role": "user", "content": "test"}])
        self.assertEqual(content, '{"ok":true}')

    def test_chat_stream_reports_only_content_deltas_and_usage(self):
        events = [
            {"choices": [{"delta": {"reasoning_content": "private", "reasoning_summary": "公开摘要"}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": '{"sections":['}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": '{"title":"解释","body":"内容"}'}, "finish_reason": None}]},
            {"choices": [], "usage": {"total_tokens": 7}},
        ]
        # Keep the payload valid for the OpenAI-compatible choices envelope.
        def handle(request):
            self.assertTrue(json.loads(request.content)["stream"])
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
            body += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            body += "data: [DONE]\n\n"
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "my-chat-model", "key_ciphertext": self.secret}
        deltas, summaries = [], []
        content, usage = ModelGateway(self.vault, httpx.MockTransport(handle)).call(
            config, [{"role": "user", "content": "test"}], on_delta=deltas.append, on_reasoning_summary=summaries.append)
        self.assertEqual(content, '{"sections":[{"title":"解释","body":"内容"}')
        self.assertEqual("".join(deltas), content)
        self.assertEqual(usage["total_tokens"], 7)
        self.assertEqual(summaries, ["公开摘要"])
        self.assertNotIn("private", content)

    def test_chat_stream_bounds_non_data_frames(self):
        body = b"x" * 262145
        handler = lambda _: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "my-chat-model", "key_ciphertext": self.secret}
        with self.assertRaises(ApiError) as raised:
            ModelGateway(self.vault, httpx.MockTransport(handler)).call(
                config, [{"role": "user", "content": "test"}], on_delta=lambda _: None)
        self.assertEqual(raised.exception.code, "MODEL_RESPONSE_TOO_LARGE")

    def test_stream_envelope_overhead_does_not_count_as_answer_size(self):
        # Real services repeat ids, model names and other metadata per token.
        event = {"id": "x"*100, "model": "model-identifier"*4,
                 "choices": [{"delta": {"content": "字"}, "finish_reason": None}]}
        body = ("data: " + json.dumps(event) + "\n\n") * 2000
        self.assertGreater(len(body.encode()), 262144)
        body += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        handler = lambda _: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "test", "key_ciphertext": self.secret}
        deltas = []
        result, _ = ModelGateway(self.vault, httpx.MockTransport(handler)).call(
            config, [], on_delta=deltas.append)
        self.assertEqual(result, "字"*2000)
        self.assertEqual(''.join(deltas), result)

    def test_stream_accepts_json_response_without_resending(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "answer"}}]})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "test", "key_ciphertext": self.secret}
        deltas = []
        result, _ = ModelGateway(self.vault, httpx.MockTransport(handler)).call(config, [], on_delta=deltas.append)
        self.assertEqual(result, 'answer')
        self.assertEqual(deltas, ['answer'])
        self.assertEqual(len(calls), 1)

    def test_custom_embedding_can_omit_dimensions_and_enforces_output(self):
        def handle(request):
            self.assertEqual(str(request.url), "https://api.example.com/v1/embeddings")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "my-embedding-model")
            self.assertNotIn("dimensions", body)
            return httpx.Response(200, json={"object": "list", "data": [
                {"index": 0, "embedding": [0.0, 3.0, 4.0]}]})
        config = {"provider": "openai_compatible", "base_url": "https://api.example.com/v1",
                  "model": "my-embedding-model", "dimensions": 3, "request_dimensions": False,
                  "key_ciphertext": self.secret}
        result, _ = EmbeddingGateway(self.vault, httpx.MockTransport(handle)).embed(config, ["text"])
        self.assertEqual(result[0], [0, 0.6, 0.8])
        config["dimensions"] = 2
        with self.assertRaises(ApiError) as raised:
            EmbeddingGateway(self.vault, httpx.MockTransport(handle)).embed(config, ["text"])
        self.assertEqual(raised.exception.code, "EMBEDDING_INVALID_RESPONSE")

    def test_invalid_endpoints_never_reach_transport(self):
        invalid = ("http://api.example.com/v1", "https://127.0.0.1/v1",
                   "https://user:pass@api.example.com/v1", "https://api.example.com:8080/v1",
                   "https://api.example.com/v1?key=x", "https://api.example.com/v1#secret",
                   "https://localhost/v1", "https://api.example.com/../v1",
                   "https://api.example.com/v1%2Fother", "https://api.example.com\\@localhost/v1")
        for url in invalid:
            with self.subTest(url=url), self.assertRaises((ValueError, ValidationError)):
                ModelInput(name="bad", base_url=url, provider="openai_compatible",
                           model="test", api_key="offline-secret")
        self.assertEqual(validate_base_url("https://api.example.com/v1/"), "https://api.example.com/v1")
        with self.assertRaises(ValidationError):
            EmbeddingConfigInput(name="invalid", provider="openai_compatible",
                                 base_url="http://localhost", model="test",
                                 dimensions=3, api_key="offline-secret")

    def test_dns_pin_rejects_all_non_public_results_and_preserves_sni(self):
        def address(ip):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]
        target = endpoint("https://api.example.com/v1", "chat/completions")
        for ip in ("127.0.0.1", "10.1.1.2", "169.254.169.254", "192.168.0.1", "0.0.0.0"):
            with patch("backend.infrastructure.models.openai_compatible.socket.getaddrinfo", return_value=address(ip)):
                with self.subTest(ip=ip), self.assertRaises(ApiError):
                    pinned_request(target)
        with patch("backend.infrastructure.models.openai_compatible.socket.getaddrinfo",
                   return_value=address("8.8.8.8") + address("10.1.1.2")):
            with self.assertRaises(ApiError):
                pinned_request(target)
        with patch("backend.infrastructure.models.openai_compatible.socket.getaddrinfo", return_value=address("8.8.8.8")) as resolver:
            pinned, headers, extensions = pinned_request(target)
        self.assertEqual(pinned, "https://8.8.8.8/v1/chat/completions")
        self.assertEqual(headers["Host"], "api.example.com")
        self.assertEqual(extensions["sni_hostname"], "api.example.com")
        self.assertEqual(resolver.call_count, 1)


if __name__ == "__main__":
    unittest.main()
