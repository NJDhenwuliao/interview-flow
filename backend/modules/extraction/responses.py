"""Decode model output without executing it or weakening source evidence checks."""
import re
from pydantic import ValidationError

from backend.core.errors import ApiError
from backend.modules.extraction.schemas import ExtractionResult, validate_evidence


def _failure(code: str, message: str, usage: dict, **counts) -> ApiError:
    error = ApiError(502, code, message)
    # Counts and already-sanitized usage only. Never persist model fragments,
    # validation messages/inputs or arbitrary field names from untrusted JSON.
    error.usage = {**usage, **counts}
    return error


def _whitespace_map(value: str) -> tuple[str, list[int], list[int]]:
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for offset, char in enumerate(value):
        if char.isspace() and chars and chars[-1] == ' ':
            ends[-1] = offset + 1
            continue
        chars.append(' ' if char.isspace() else char)
        starts.append(offset)
        ends.append(offset + 1)
    return ''.join(chars), starts, ends


def parse_extraction(content: str, source: str, usage: dict) -> tuple[ExtractionResult, dict]:
    normalized = content.strip()
    fence = re.fullmatch(r'```(?:json)?[ \t]*\r?\n(.*?)\r?\n```', normalized,
                         flags=re.DOTALL | re.IGNORECASE)
    if fence:
        normalized = fence.group(1)
    try:
        result = ExtractionResult.model_validate_json(normalized)
    except ValidationError as validation:
        errors = validation.errors(include_input=False, include_context=False, include_url=False)
        invalid_json = any(e['type'] == 'json_invalid' for e in errors)
        raise _failure('EXTRACTION_INVALID_JSON' if invalid_json else 'EXTRACTION_INVALID_FIELDS',
                       '模型没有返回完整有效的JSON' if invalid_json else '模型返回的字段或取值不符合面经整理格式',
                       usage, validation_error_count=len(errors)) from None

    # Collapse whitespace runs to ONE separator, never delete all whitespace:
    # "a b" must not become "ab" (significant in code and technical terms).
    canonical, starts, ends = _whitespace_map(source)
    restored = 0
    unmatched = 0
    data = result.model_dump()

    def visit(value):
        nonlocal restored, unmatched
        if isinstance(value, dict):
            evidence = value.get('evidence')
            if isinstance(evidence, str) and evidence and evidence not in source:
                quote = _whitespace_map(evidence)[0].strip()
                offset = canonical.find(quote) if quote else -1
                if offset >= 0 and canonical.find(quote, offset + 1) < 0:
                    value['evidence'] = source[starts[offset]:ends[offset + len(quote) - 1]]
                    restored += 1
                else:
                    unmatched += 1
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(data)
    if unmatched:
        raise _failure('EXTRACTION_INVALID_EVIDENCE', '模型引用未能在原文中准确定位', usage,
                       unmatched_evidence_count=unmatched) from None
    try:
        # Revalidate field length after restoring the actual raw whitespace.
        result = ExtractionResult.model_validate(data)
        validate_evidence(result, source)
    except ValueError:
        raise _failure('EXTRACTION_INVALID_EVIDENCE', '模型证据不符合原文引用要求', usage,
                       evidence_validation_failed=1) from None
    if restored:
        usage = {**usage, 'evidence_whitespace_restored': restored}
    return result, usage
