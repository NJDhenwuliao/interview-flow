"""Bounded OpenAI-compatible chat completions with encrypted per-user keys."""

import json
from pathlib import Path
import time

from cryptography.fernet import Fernet, InvalidToken
import httpx

from .errors import ApiError
from .extraction_schema import ExtractionResult, validate_evidence
from .openai_compatible import endpoint, pinned_request

ENDPOINT = "https://api.deepseek.com/chat/completions"


class KeyVault:
    def __init__(self, key: str | None):
        self.key = key

    def cipher(self):
        try:
            if not self.key:
                raise ValueError()
            return Fernet(self.key.encode("ascii"))
        except (ValueError, UnicodeError):
            raise ApiError(503, "MODEL_KEY_UNAVAILABLE", "请先配置服务器 MODEL_ENCRYPTION_KEY") from None

    def encrypt(self, secret: str) -> str:
        return self.cipher().encrypt(secret.encode()).decode()

    def decrypt(self, encrypted: str) -> str:
        try:
            return self.cipher().decrypt(encrypted.encode()).decode()
        except (InvalidToken, UnicodeError):
            raise ApiError(503, "MODEL_KEY_UNAVAILABLE", "模型凭据无法解密，请检查加密主密钥") from None


class ModelGateway:
    def __init__(self, vault: KeyVault, transport=None):
        self.vault = vault
        self.transport = transport  # Only injected by offline tests, never from API input.

    def call(self, config: dict, messages: list, *, probe=False, max_output_tokens=6000) -> tuple[str, dict]:
        if not isinstance(max_output_tokens, int) or isinstance(max_output_tokens, bool) or not 32 <= max_output_tokens <= 6000:
            raise ValueError("Output budget outside supported bounds")
        if config["provider"] not in ("deepseek", "openai_compatible"):
            raise ApiError(422, "MODEL_UNSUPPORTED", "不支持的聊天模型协议")
        base_url = config.get("base_url") or "https://api.deepseek.com"
        target, host_headers, extensions = pinned_request(endpoint(base_url, "chat/completions"), self.transport)
        key = self.vault.decrypt(config["key_ciphertext"])
        started = time.monotonic()
        measured = {}
        payload = {"model": config["model"], "messages": messages, "stream": False,
                   "max_tokens": 32 if probe else max_output_tokens}
        if not probe and config.get("json_mode", True):
            payload["response_format"] = {"type": "json_object"}
        try:
            # No automatic retries, redirects or environment proxy credentials.
            with httpx.Client(timeout=httpx.Timeout(12 if probe else 60, connect=5),
                              trust_env=False, follow_redirects=False, transport=self.transport) as client:
                with client.stream("POST", target, headers={**host_headers, "Authorization": f"Bearer {key}"},
                                   extensions=extensions, json=payload) as response:
                    if response.status_code != 200:
                        status = response.status_code
                        code = "MODEL_AUTH_FAILED" if status in (401, 403) else (
                            "MODEL_RATE_LIMITED" if status == 429 else "MODEL_REQUEST_FAILED")
                        raise ApiError(502, code, "模型请求失败，请检查密钥、余额、模型权限或稍后重试")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 262144 or time.monotonic() - started > (15 if probe else 75):
                            raise ApiError(502, "MODEL_RESPONSE_LIMIT", "模型响应超出大小或时间限制")
                    value = json.loads(body)
            usage = value.get("usage", {})
            measured = {k: v for k, v in usage.items()
                        if k in ("prompt_tokens", "completion_tokens", "total_tokens")
                        and isinstance(v, int) and not isinstance(v, bool) and v >= 0}
            measured["latency_ms"] = int((time.monotonic() - started) * 1000)
            choice = value["choices"][0]
            if choice.get("finish_reason") != "stop" or not isinstance(choice["message"]["content"], str):
                raise ValueError()
            return choice["message"]["content"], measured
        except httpx.TimeoutException:
            raise ApiError(504, "MODEL_OUTCOME_UNKNOWN", "模型请求超时，可能已计费；不会自动重试") from None
        except httpx.HTTPError:
            raise ApiError(502, "MODEL_OUTCOME_UNKNOWN", "模型连接中断，结果未知；不会自动重试") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            failure = ApiError(502, "MODEL_INVALID_RESPONSE", "模型返回格式不符合要求")
            failure.usage = measured
            raise failure from None

    def probe(self, config):
        if config.get("purpose") == "vision":
            from io import BytesIO
            import base64
            from PIL import Image
            buf = BytesIO()
            Image.new("RGB", (32, 32), "red").save(buf, "PNG")
            content, usage = self.call(config, [{"role": "user", "content": [
                {"type": "text", "text": "Describe the color of this image in one word."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}}
            ]}], probe=True)
            if "red" not in content.lower() and "红" not in content:
                raise ApiError(502, "VISION_PROBE_FAILED", "模型未正确识别测试图片，请检查视觉能力")
            return {"ok": True, "usage": usage}
        _, usage = self.call(config, [{"role": "user", "content": "Reply with OK."}], probe=True)
        return {"ok": True, "usage": usage}

    def transcribe(self, config, tiles):
        from .image_schema import RecognitionResult
        prompt = Path(__file__).with_name("prompts").joinpath("image_transcription_v1.txt").read_text(encoding="utf-8")
        images = []
        for x, y, url in tiles:
            images.extend([{"type": "text", "text": f"原图分片坐标 x={x}, y={y}"},
                           {"type": "image_url", "image_url": {"url": url}}])
        content, usage = self.call(config, [{"role": "system", "content": prompt},
                                           {"role": "user", "content": images}])
        try:
            return RecognitionResult.model_validate_json(content), usage
        except ValueError:
            exc = ApiError(502, "RECOGNITION_INVALID", "图片识别格式不符合要求，请核对后主动重试")
            exc.usage = usage
            raise exc from None

    def extract(self, config, source: str):
        prompt = Path(__file__).with_name("prompts").joinpath("extraction_v1.txt").read_text(encoding="utf-8")
        content, usage = self.call(config, [
            {"role": "system", "content": prompt + "\nJSON Schema:\n" + json.dumps(
                ExtractionResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps({"source_text": source}, ensure_ascii=False)},
        ])
        try:
            result = ExtractionResult.model_validate_json(content)
            validate_evidence(result, source)
        except ValueError:
            raise ApiError(502, "EXTRACTION_INVALID", "抽取结构或证据校验失败；请检查原文后主动重试") from None
        return result, usage
