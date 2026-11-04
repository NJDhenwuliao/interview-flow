"""Single-request OCR adapters. No SDK, callbacks, URL fetches or paid retries."""
import json
import math
import time

import httpx

from backend.core.errors import ApiError
from backend.infrastructure.models.openai_compatible import endpoint, pinned_request
from backend.modules.image_imports.schemas import RecognitionResult


def parse_result(value: dict, mode: str) -> tuple[RecognitionResult, dict]:
    warnings = []
    usage = {}
    if mode == "paddleocr":
        if type(value.get("errorCode")) is not int or value["errorCode"] != 0:
            raise ValueError("OCR service rejected the request")
        pages = value["result"]["ocrResults"]
        if not isinstance(pages, list) or len(pages) != 1:
            raise ValueError("One input image must yield exactly one page")
        result = pages[0]["prunedResult"]
        lines, scores = result["rec_texts"], result.get("rec_scores")
        if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
            raise ValueError("Invalid OCR text")
        if scores is not None:
            if not isinstance(scores, list) or len(scores) != len(lines) or any(
                type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1 for score in scores
            ):
                raise ValueError("Invalid recognition confidence")
            if any(score < 0.8 for score in scores):
                warnings.append("部分文字的OCR识别置信度较低，请对照原图核对。")
        else:
            warnings.append("OCR服务未提供文字置信度，请对照原图核对。")
        body = "\n".join(lines)
    elif mode == "mistral_ocr":
        pages = value["pages"]
        if not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0]["markdown"], str):
            raise ValueError("Invalid OCR page")
        body = pages[0]["markdown"]
        # OCR endpoints do not supply the multimodal ambiguity contract.
        warnings.append("OCR转录尚未人工核对，请检查编号、代码和被截断的文字。")
        reported = value.get("usage_info") or {}
        usage = {k: v for k, v in reported.items() if k in ("pages_processed", "doc_size_bytes")
                 and type(v) is int and v >= 0}
    else:
        raise ValueError("Unsupported OCR protocol")
    result = RecognitionResult(text=body, warnings=warnings)
    if not result.text:
        raise ApiError(502, "NO_RECOGNIZABLE_TEXT", "OCR未识别到文字，请检查原图")
    return result, usage


def transcribe(config: dict, images: list, vault, transport=None) -> tuple[RecognitionResult, dict]:
    mode = config.get("recognition_mode")
    if mode not in ("paddleocr", "mistral_ocr") or len(images) != 1:
        raise ApiError(422, "OCR_INPUT_INVALID", "请选择支持的OCR协议并提交一张完整图片")
    data_url = images[0][2]
    if not isinstance(data_url, str) or not data_url.startswith(("data:image/jpeg;base64,", "data:image/png;base64,")):
        raise ApiError(422, "OCR_INPUT_INVALID", "OCR只接受经过校验的图片内容")
    payload = ({"file": data_url.split(",", 1)[1], "fileType": 1, "visualize": False}
               if mode == "paddleocr" else
               {"model": config["model"], "document": {"type": "image_url", "image_url": data_url},
                "include_image_base64": False})
    target, host_headers, extensions = pinned_request(endpoint(config["base_url"], "ocr"), transport)
    key = vault.decrypt(config["key_ciphertext"])
    started = time.monotonic()
    measured = {}
    try:
        with httpx.Client(timeout=httpx.Timeout(60, connect=5), trust_env=False,
                          follow_redirects=False, transport=transport) as client:
            with client.stream("POST", target, headers={**host_headers, "Authorization": f"Bearer {key}"},
                               extensions=extensions, json=payload) as response:
                if response.status_code != 200:
                    code = ("MODEL_AUTH_FAILED" if response.status_code in (401, 403) else
                            "MODEL_RATE_LIMITED" if response.status_code == 429 else "OCR_REQUEST_FAILED")
                    raise ApiError(502, code, "OCR请求失败，请检查服务地址、凭据与额度")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 2 * 1024 * 1024 or time.monotonic() - started > 75:
                        raise ApiError(502, "MODEL_RESPONSE_LIMIT", "OCR响应超出大小或时间限制")
                value = json.loads(body)
        if mode == "mistral_ocr" and isinstance(value, dict):
            reported = value.get("usage_info")
            if isinstance(reported, dict):
                measured = {k: v for k, v in reported.items() if k in ("pages_processed", "doc_size_bytes")
                            and type(v) is int and v >= 0}
        result, _ = parse_result(value, mode)
        measured["latency_ms"] = int((time.monotonic() - started) * 1000)
        return result, measured
    except (httpx.TimeoutException, httpx.HTTPError):
        raise ApiError(504, "MODEL_OUTCOME_UNKNOWN", "OCR请求结果未知，可能已计费；不会自动重试") from None
    except ApiError as failure:
        failure.usage = measured
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        failure = ApiError(502, "OCR_INVALID_RESPONSE", "OCR返回格式不符合所选协议，或转录超过20000字符")
        failure.usage = measured
        raise failure from None
