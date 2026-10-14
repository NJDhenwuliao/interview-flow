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
