"""Bounded OpenAI-compatible chat completions with encrypted per-user keys."""

import json
from backend.core.paths import PROMPTS_ROOT
import re
import time

from cryptography.fernet import Fernet, InvalidToken
import httpx
from pydantic import ValidationError

from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ExtractionResult
from backend.infrastructure.models.openai_compatible import endpoint, pinned_request

ENDPOINT = "https://api.deepseek.com/chat/completions"
MAX_CONTENT_BYTES = 262144
MAX_STREAM_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_TOKENS = 16384


def stream_lines(response, started, seconds):
    """Bound wire data separately from content: SSE envelopes repeat per token."""
    pending = bytearray()
    received = 0
    for chunk in response.iter_bytes():
        received += len(chunk)
        if received > MAX_STREAM_BYTES:
            raise ApiError(502, "MODEL_RESPONSE_TOO_LARGE", "模型流式响应过大，请缩小问题范围")
        if time.monotonic() - started > seconds:
            raise ApiError(504, "MODEL_RESPONSE_TIMEOUT", "模型生成超过时间限制，请缩短问题或使用响应更快的模型")
        pending.extend(chunk)
        while (end := pending.find(b'\n')) >= 0:
            if end > MAX_CONTENT_BYTES:
                raise ApiError(502, "MODEL_RESPONSE_TOO_LARGE", "模型单个响应片段过大")
            yield bytes(pending[:end]).decode('utf-8').rstrip('\r')
            del pending[:end + 1]
        if len(pending) > MAX_CONTENT_BYTES:
            raise ApiError(502, "MODEL_RESPONSE_TOO_LARGE", "模型单个响应片段过大")
    if pending:
        yield bytes(pending).decode('utf-8').rstrip('\r')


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

    def call(self, config: dict, messages: list, *, probe=False, max_output_tokens=6000, on_delta=None,
             on_reasoning_summary=None, timeout_seconds=75) -> tuple[str, dict]:
        if not isinstance(max_output_tokens, int) or isinstance(max_output_tokens, bool) or not 32 <= max_output_tokens <= MAX_OUTPUT_TOKENS:
            raise ValueError("Output budget outside supported bounds")
        if not isinstance(timeout_seconds, int) or isinstance(timeout_seconds, bool) or not 15 <= timeout_seconds <= 150:
            raise ValueError("Time budget outside supported bounds")
        if config["provider"] not in ("deepseek", "openai_compatible"):
            raise ApiError(422, "MODEL_UNSUPPORTED", "不支持的聊天模型协议")
        base_url = config.get("base_url") or "https://api.deepseek.com"
        target, host_headers, extensions = pinned_request(endpoint(base_url, "chat/completions"), self.transport)
        key = self.vault.decrypt(config["key_ciphertext"])
        started = time.monotonic()
        measured = {}
        payload = {"model": config["model"], "messages": messages, "stream": bool(on_delta),
                   "max_tokens": 32 if probe else max_output_tokens}
        # The legacy fixed DeepSeek configuration only supports an 8K output
        # window; custom compatible configurations retain the requested budget.
        if config["provider"] == "deepseek":
            payload["max_tokens"] = min(payload["max_tokens"], 8192)
        if config.get("recognition_mode") == "openai_ocr":
            payload["temperature"] = 0
        if not probe and config.get("json_mode", True):
            payload["response_format"] = {"type": "json_object"}
        try:
            # No automatic retries, redirects or environment proxy credentials.
            with httpx.Client(timeout=httpx.Timeout(12 if probe else timeout_seconds, connect=5),
                              trust_env=False, follow_redirects=False, transport=self.transport) as client:
                with client.stream("POST", target, headers={**host_headers, "Authorization": f"Bearer {key}"},
                                   extensions=extensions, json=payload) as response:
                    if response.status_code != 200:
                        status = response.status_code
                        code = "MODEL_AUTH_FAILED" if status in (401, 403) else (
                            "MODEL_RATE_LIMITED" if status == 429 else "MODEL_REQUEST_FAILED")
                        raise ApiError(502, code, "模型请求失败，请检查密钥、余额、模型权限或稍后重试")
                    streaming = bool(on_delta) and 'application/json' not in response.headers.get('content-type', '')
                    if streaming:
                        content_parts, usage, finish_reason, content_bytes = [], {}, None, 0
                        for line in stream_lines(response, started, 15 if probe else timeout_seconds):
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                event = json.loads(data)
                                choices = event.get("choices") or [{}]
                                choice = choices[0] if choices else {}
                                delta = choice.get("delta", {}).get("content")
                                summary = choice.get("delta", {}).get("reasoning_summary")
                                if choice.get("finish_reason"):
                                    finish_reason = choice["finish_reason"]
                                if isinstance(event.get("usage"), dict):
                                    usage = event["usage"]
                            except (ValueError, KeyError, IndexError, TypeError):
                                continue
                            if isinstance(delta, str):
                                content_bytes += len(delta.encode('utf-8'))
                                if content_bytes > MAX_CONTENT_BYTES:
                                    raise ApiError(502, "MODEL_RESPONSE_TOO_LARGE", "模型回答过长，请缩小问题范围")
                                content_parts.append(delta)
                                on_delta(delta)
                            # Only an explicitly public summary, never private/raw
                            # reasoning_content or hidden chain-of-thought fields.
                            if isinstance(summary, str) and on_reasoning_summary:
                                on_reasoning_summary(summary)
                        value = {"usage": usage, "choices": [{
                            "finish_reason": finish_reason, "message": {"content": "".join(content_parts)}}]}
                    else:
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > MAX_CONTENT_BYTES or time.monotonic() - started > (15 if probe else timeout_seconds):
                                raise ApiError(502, "MODEL_RESPONSE_LIMIT", "模型响应超出大小或时间限制")
                        value = json.loads(body)
            usage = value.get("usage", {})
            measured = {k: v for k, v in usage.items()
                        if k in ("prompt_tokens", "completion_tokens", "total_tokens")
                        and isinstance(v, int) and not isinstance(v, bool) and v >= 0}
            measured["latency_ms"] = int((time.monotonic() - started) * 1000)
            details = usage.get("completion_tokens_details")
            reasoning_tokens = details.get("reasoning_tokens") if isinstance(details, dict) else None
            if isinstance(reasoning_tokens, int) and not isinstance(reasoning_tokens, bool) and reasoning_tokens >= 0:
                measured["reasoning_tokens"] = reasoning_tokens
            measured["output_token_limit"] = payload["max_tokens"]
            choice = value["choices"][0]
            reason = choice.get("finish_reason")
            code_message = {
                "length": ("MODEL_OUTPUT_TRUNCATED", "模型达到输出上限，回答未完成；不会自动重试"),
                "content_filter": ("MODEL_RESPONSE_FILTERED", "供应商未返回可用回答，请调整内容或模型"),
            }.get(reason)
            if code_message:
                failure = ApiError(502, *code_message)
                failure.usage = measured
                raise failure
            message = choice["message"]
            content = message.get("content")
            # Standard compatible APIs may encode text as typed content parts.
            if isinstance(content, list) and all(isinstance(p, dict) and p.get("type") == "text"
                                                  and isinstance(p.get("text"), str) for p in content):
                content = "".join(p["text"] for p in content)
            if message.get("refusal") or (isinstance(content, str) and not content.strip()):
                failure = ApiError(502, "MODEL_EMPTY_RESPONSE", "模型没有返回正文，请检查模型配置或选择其他模型")
                failure.usage = measured
                raise failure
            # Non-stream compatible services sometimes omit the optional finish
            # marker. Consumers still validate their complete structured schema.
            if reason not in (None, "stop") or (streaming and reason is None) or not isinstance(content, str):
                raise ValueError()
            if on_delta and not streaming:
                # Some compatible services return JSON despite stream=true.
                on_delta(content)
            return content, measured
        except httpx.TimeoutException as exc:
            failure = ApiError(504, "MODEL_OUTCOME_UNKNOWN", "模型请求超时，可能已计费；不会自动重试")
            phase = 'connect_timeout' if isinstance(exc,httpx.ConnectTimeout) else ('read_timeout' if isinstance(exc,httpx.ReadTimeout) else 'transport_timeout')
            failure.usage = {**measured,'failure_kind':phase,'latency_ms':int((time.monotonic()-started)*1000)}
            raise failure from None
        except httpx.HTTPError:
            failure = ApiError(502, "MODEL_OUTCOME_UNKNOWN", "模型连接中断，结果未知；不会自动重试")
            failure.usage = {**measured,'failure_kind':'connection_interrupted','latency_ms':int((time.monotonic()-started)*1000)}
            raise failure from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            failure = ApiError(502, "MODEL_INVALID_RESPONSE", "模型返回格式不符合要求")
            failure.usage = measured
            raise failure from None

    def probe(self, config):
        if config.get("purpose") == "vision":
            from io import BytesIO
            import base64
            from PIL import Image, ImageDraw
            buf = BytesIO()
            image = Image.new("RGB", (320, 100), "white")
            ImageDraw.Draw(image).text((20, 25), "OCR TEST 123", fill="black", font_size=32)
            image.save(buf, "PNG")
            result, usage = self.transcribe(
                config, [(0, 0, "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())],
                probe=True,
            )
            if "123" not in result.text:
                failure = ApiError(502, "OCR_PROBE_FAILED", "未识别出测试图片中的123，请检查模型的图片识别能力、所选协议与识别指令")
                failure.usage = usage
                raise failure
            return {"ok": True, "usage": usage}
        _, usage = self.call(config, [{"role": "user", "content": "Reply with OK."}], probe=True)
        return {"ok": True, "usage": usage}

    def transcribe(self, config, tiles, *, probe=False):
        if config.get("recognition_mode") == "openai_ocr":
            from backend.modules.image_imports.schemas import RecognitionResult
            if (len(tiles) != 1 or not isinstance(tiles[0][2], str)
                    or not tiles[0][2].startswith(("data:image/jpeg;base64,", "data:image/png;base64,"))):
                raise ApiError(422, "OCR_INPUT_INVALID", "通用OCR只接受一张经过校验的完整图片")
            # This is a protocol, not a model/provider registry. No system role,
            # JSON-only response parameter or model-specific dispatch is needed.
            content, usage = self.call(config | {"json_mode": False}, [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": tiles[0][2]}},
                {"type": "text", "text": config.get("ocr_prompt") or "OCR:"},
            ]}], probe=probe)
            try:
                result = RecognitionResult(text=content, warnings=[
                    "OCR转录尚未人工核对，请检查编号、代码和被截断的文字。",
                ])
            except ValidationError as validation:
                too_long = any(error["type"] == "string_too_long" for error in
                               validation.errors(include_input=False, include_context=False, include_url=False))
                failure = (ApiError(502, "RECOGNITION_TEXT_TOO_LONG", "OCR转录超过20000字符，请拆分图片后录入")
                           if too_long else ApiError(502, "OCR_INVALID_RESPONSE", "OCR返回文字包含不支持的字符"))
                failure.usage = usage
                raise failure from None
            if not result.text:
                failure = ApiError(502, "NO_RECOGNIZABLE_TEXT", "OCR模型返回了空转录，请核对图片内容")
                failure.usage = usage
                raise failure
            return result, usage
        if config.get("recognition_mode", "multimodal") != "multimodal":
            from backend.infrastructure.models.ocr_gateway import transcribe
            return transcribe(config, tiles, self.vault, self.transport)
        from backend.modules.image_imports.schemas import RecognitionResult
        prompt = PROMPTS_ROOT.joinpath("image_transcription_v1.txt").read_text(encoding="utf-8")
        images = []
        for x, y, url in tiles:
            images.extend([{"type": "text", "text": f"原图分片坐标 x={x}, y={y}"},
                           {"type": "image_url", "image_url": {"url": url}}])
        content, usage = self.call(config, [{"role": "system", "content": prompt},
                                           {"role": "user", "content": images}],
                                   probe=probe)
        # Some compatible vision models wrap valid JSON in a Markdown code block.
        # Only unwrap a whole response; never pick a JSON fragment from prose.
        normalized = content.strip()
        fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```",
                             normalized, flags=re.DOTALL | re.IGNORECASE)
        if fence:
            normalized = fence.group(1)
        try:
            result = RecognitionResult.model_validate_json(normalized)
        except ValidationError as validation:
            # Read only error types/locations, never retain or log private input.
            errors = validation.errors(include_input=False, include_context=False, include_url=False)
            if any(item["type"] == "json_invalid" for item in errors):
                code, message = "RECOGNITION_INVALID_JSON", "图片模型未返回完整有效的 JSON 转录，请检查模型的结构化输出能力"
            elif any(item["loc"] == ("text",) and item["type"] == "string_too_long" for item in errors):
                code, message = "RECOGNITION_TEXT_TOO_LONG", "图片转录超过 20000 字符，请分成较小的图片导入"
            else:
                code, message = "RECOGNITION_INVALID_FIELDS", "图片转录字段不符合要求：text 必须是文字，warnings 必须是文字数组，schema_version 必须是 1"
            exc = ApiError(502, code, message)
            exc.usage = usage
            raise exc from None
        if not result.text:
            exc = ApiError(502, "NO_RECOGNIZABLE_TEXT", "图片模型返回了空转录，请核对图片内容")
            exc.usage = usage
            raise exc
        return result, usage

    def extract(self, config, source: str):
        from backend.modules.extraction.responses import parse_extraction
        prompt = PROMPTS_ROOT.joinpath("extraction_v1.txt").read_text(encoding="utf-8")
        content, usage = self.call(config, [
            {"role": "system", "content": prompt + "\nJSON Schema:\n" + json.dumps(
                ExtractionResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps({"source_text": source}, ensure_ascii=False)},
        ])
        return parse_extraction(content, source, usage)
