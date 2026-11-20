"""Normalize optional annotations and resolve exact evidence without another model call."""
import json
import re
from pydantic import Field
from backend.core.schemas import InputModel
from backend.modules.mock_interviews.schemas import MockReview, TurnObservation
from backend.modules.practice.criteria import Proposal, clean_proposals


class ResponseError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class QuoteEvidence(InputModel):
    message_id: str
    quote: str = Field(min_length=1, max_length=1200)


class ReviewOutput(MockReview):
    # Character arithmetic is a server responsibility, not an LLM task.
    evidence: list[QuoteEvidence] = Field(min_length=1, max_length=6)
    practice_candidates: list[Proposal] = Field(default_factory=list, max_length=2)


def decode(raw):
    normalized = raw.strip()
    fence = re.fullmatch(r'```(?:json)?[ \t]*\r?\n(.*?)\r?\n```', normalized,
                         flags=re.DOTALL | re.IGNORECASE)
    try:
        value = json.loads(fence.group(1) if fence else normalized)
    except (ValueError, TypeError):
        raise ResponseError('COACHING_INVALID_JSON') from None
    if not isinstance(value, dict):
        raise ResponseError('COACHING_INVALID_FIELDS')
    return value


def normalize_turn(value, payload):
    value = dict(value)
    bodies = {str(m['id']): m['body'] for m in payload.get('messages', []) if m['role'] == 'user'}
    observations = []
    for item in (value.get('observations') or [])[:4] if isinstance(value.get('observations', []), list) else []:
        try:
            observation = TurnObservation.model_validate(item)
        except ValueError:
            continue
        if observation.quote in bodies.get(str(observation.message_id), ''):
            observations.append(observation.model_dump(mode='json'))
    value['observations'] = observations
    blueprint = value.get('blueprint') or payload.get('blueprint') or {}
    competencies = blueprint.get('competencies', []) if isinstance(blueprint, dict) else []
    if not isinstance(competencies, list):competencies = []
    names = {x['name'] for x in competencies
             if isinstance(x, dict) and isinstance(x.get('name'), str)}
    coverage = value.get('coverage_delta')
    value['coverage_delta'] = {k: v for k, v in coverage.items() if k in names and v in ('introduced', 'explored', 'sufficient')} if isinstance(coverage, dict) else {}
    return value


def resolve_review(value, payload):
    value = dict(value)
    bodies = {str(m['id']): m['body'] for m in payload['messages'] if m['role'] == 'user'}
    evidence = value.get('evidence')
    if not isinstance(evidence, list):
        raise ResponseError('COACHING_INVALID_EVIDENCE')
    resolved = []
    for item in evidence:
        if not isinstance(item, dict):
            raise ResponseError('COACHING_INVALID_EVIDENCE')
        body, quote = bodies.get(str(item.get('message_id')), ''), item.get('quote')
        if not isinstance(quote, str) or not quote or quote not in body:
            raise ResponseError('COACHING_INVALID_EVIDENCE')
        # Honor an exact old-format range; otherwise locate a unique verbatim quote.
        start, end = item.get('start'), item.get('end')
        if not (type(start) is int and type(end) is int and 0 <= start < end <= len(body) and body[start:end] == quote):
            start = body.find(quote)
            if body.find(quote, start + 1) != -1:
                raise ResponseError('COACHING_AMBIGUOUS_EVIDENCE')
            end = start + len(quote)
        resolved.append({'message_id': item['message_id'], 'quote': quote, 'start': start, 'end': end})
    value['evidence'] = resolved
    value['practice_candidates'] = clean_proposals(value.get('practice_candidates'), payload)
    return value
