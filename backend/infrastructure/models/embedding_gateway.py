"""Bounded OpenAI-compatible embeddings; strict space and vector validation."""
from dataclasses import dataclass
import json
import math
import time

import httpx

from backend.core.errors import ApiError
from backend.infrastructure.models.chat_gateway import KeyVault
from backend.infrastructure.models.openai_compatible import endpoint, pinned_request


@dataclass(frozen=True)
class EmbeddingProfile:
    provider: str
    model: str
    endpoint: str
    dimensions: int
    preprocessing: str = "reference_raw_v1"
    # Application limits, deliberately lower than the provider's limits.
    batch_size: int = 4
    max_input_bytes: int = 12000


SILICONFLOW = EmbeddingProfile(
    "siliconflow", "Qwen/Qwen3-Embedding-0.6B",
    "https://api.siliconflow.cn/v1/embeddings", 1024,
)


class EmbeddingGateway:
    def __init__(self, vault: KeyVault, transport=None):
        self.vault, self.transport = vault, transport

    def embed(self, config: dict, inputs: list[str]) -> tuple[list[list[float]], dict]:
        if config["provider"] not in ("siliconflow", "openai_compatible"):
            raise ApiError(422, "EMBEDDING_UNSUPPORTED", "不支持的 Embedding 协议")
        dimensions = config.get("dimensions", 1024 if config["provider"] == "siliconflow" else None)
        if type(dimensions) is not int or not 1 <= dimensions <= 2000:
            raise ApiError(422, "EMBEDDING_UNSUPPORTED", "Embedding 维度无效")
        target, host_headers, extensions = pinned_request(
            endpoint(config.get("base_url") or "https://api.siliconflow.cn/v1", "embeddings"), self.transport)
        profile = EmbeddingProfile(config["provider"], config["model"], target, dimensions)
        if not isinstance(inputs, list) or not 1 <= len(inputs) <= profile.batch_size:
            raise ApiError(422, "EMBEDDING_INPUT_LIMIT", "单次 Embedding 请求最多4个文本片段")
        try:
            if any(not isinstance(s, str) or not s.strip() or "\0" in s
                   or len(s.encode("utf-8")) > profile.max_input_bytes for s in inputs):
                raise ValueError()
        except (ValueError, UnicodeError):
            raise ApiError(422, "EMBEDDING_INPUT_LIMIT", "文本为空或超限；不会静默截断") from None
        key = self.vault.decrypt(config["key_ciphertext"])
        measured = {}
        started = time.monotonic()
        try:
            with httpx.Client(timeout=httpx.Timeout(45, connect=5), trust_env=False,
                              follow_redirects=False, transport=self.transport) as client:
                with client.stream("POST", target,
                                   headers={**host_headers, "Authorization": f"Bearer {key}"},
                                   extensions=extensions,
                                   json={"model": profile.model, "input": inputs,
                                         "encoding_format": "float",
                                         **({"dimensions": profile.dimensions} if config.get(
                                             "request_dimensions", config["provider"] == "siliconflow") else {})}) as response:
                    if response.status_code != 200:
                        code = ("EMBEDDING_AUTH_FAILED" if response.status_code in (401, 403) else
                                "EMBEDDING_RATE_LIMITED" if response.status_code == 429 else "EMBEDDING_REQUEST_FAILED")
                        raise ApiError(502, code, "Embedding 请求失败，请检查权限、余额或稍后主动重试")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 524288 or time.monotonic() - started > 60:
                            raise ApiError(502, "EMBEDDING_RESPONSE_LIMIT", "Embedding 响应超限，可能已计费")
                    value = json.loads(body)
            usage = value.get("usage", {})
            if not isinstance(usage, dict):
                raise ValueError()
            measured = {k: v for k, v in usage.items() if k in ("prompt_tokens", "total_tokens")
                        and type(v) is int and v >= 0}
            measured["latency_ms"] = int((time.monotonic() - started) * 1000)
            if value.get("model", profile.model) != profile.model or value.get("object") != "list":
                raise ValueError()
            rows = value["data"]
            if not isinstance(rows, list) or len(rows) != len(inputs):
                raise ValueError()
            ordered = {}
            for row in rows:
                index, vector = row["index"], row["embedding"]
                if type(index) is not int or not 0 <= index < len(inputs) or index in ordered:
                    raise ValueError()
                if not isinstance(vector, list) or len(vector) != profile.dimensions:
                    raise ValueError()
                if any(type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 1e30 for n in vector):
                    raise ValueError()
                norm = math.sqrt(math.fsum(n * n for n in vector))
                if not math.isfinite(norm) or norm < 1e-20:
                    raise ValueError()
                # Both documents and queries use exactly this versioned normalization.
                ordered[index] = [n / norm for n in vector]
            return [ordered[i] for i in range(len(inputs))], measured
        except httpx.TimeoutException:
            raise ApiError(504, "EMBEDDING_OUTCOME_UNKNOWN", "Embedding 超时，可能已计费；不会自动重试") from None
        except httpx.HTTPError:
            raise ApiError(502, "EMBEDDING_OUTCOME_UNKNOWN", "Embedding 连接中断；不会自动重试") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):
            failure = ApiError(502, "EMBEDDING_INVALID_RESPONSE", "Embedding 返回的模型、维度或向量不符合要求")
            failure.usage = measured
            raise failure from None
