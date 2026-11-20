from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator, model_validator
from backend.core.schemas import InputModel
from backend.modules.interviews.schemas import TrainingShortcoming

Action = Literal['ask_new', 'follow_up', 'clarify', 'answer_candidate', 'transition', 'conclude']


class MockCreate(InputModel):
    interaction_mode: Literal['text','voice'] = 'text'
    role: str = Field(min_length=1, max_length=200)
    company: str = Field(default='', max_length=200)
    jd: str = Field(default='', max_length=6000)
    minutes: Literal[15, 30, 45] = 30
    use_bank: bool = True
    model_config_id: UUID | None = None
    consent: Literal[True]

    @field_validator('role')
    @classmethod
    def role_nonempty(cls, value):
        if not value.strip() or '\0' in value:
            raise ValueError('Invalid role')
        return value.strip()


class MockVersion(InputModel):
    row_version: int = Field(ge=1)


class MockSend(MockVersion):
    current_question_id: UUID
    body: str = Field(min_length=1, max_length=8000)
    intent: Literal['answer', 'clarify', 'correction', 'candidate_question', 'skip'] = 'answer'

    @field_validator('body')
    @classmethod
    def body_valid(cls, value):
        if not value.strip() or '\0' in value:
            raise ValueError('Empty answer')
        return value.strip()


class MockDraft(InputModel):
    question_id: UUID | None = None
    row_version: int = Field(ge=0)
    body: str = Field(max_length=8000)


class Competency(InputModel):
    name: str = Field(min_length=1, max_length=80)
    weight: int = Field(ge=1, le=10)


class Blueprint(InputModel):
    level: str = Field(min_length=1, max_length=200)
    competencies: list[Competency] = Field(min_length=3, max_length=6)
    emphasis: str = Field(min_length=1, max_length=1200)

    @model_validator(mode='after')
    def distinct_names(self):
        if len({x.name for x in self.competencies}) != len(self.competencies):
            raise ValueError('Duplicate competencies')
        return self


class TurnControl(InputModel):
    action: Action
    topic: str = Field(min_length=1, max_length=100)
    source_mode: Literal['generated', 'bank', 'adapted'] = 'generated'
    source_ids: list[UUID] = Field(default_factory=list, max_length=3)
    area: Literal['introduction','project','foundation','scenario','candidate'] = 'project'

    @model_validator(mode='after')
    def source_contract(self):
        if (self.source_mode == 'generated') != (not self.source_ids):
            raise ValueError('Question provenance mismatch')
        return self


class TurnObservation(InputModel):
    message_id: UUID
    quote: str = Field(min_length=1, max_length=600)
    note: str = Field(min_length=1, max_length=500)


class MockTurn(InputModel):
    control: TurnControl
    utterance: str = Field(min_length=1, max_length=2500)
    observations: list[TurnObservation] = Field(default_factory=list, max_length=4)
    coverage_delta: dict[str, Literal['introduced', 'explored', 'sufficient']] = Field(default_factory=dict, max_length=6)

    def validate_payload(self, payload):
        if self.control.action not in payload['allowed_actions']:
            raise ValueError('Action outside current envelope')
        sources = {str(x['id']) for x in payload.get('bank', [])}
        if any(str(x) not in sources for x in self.control.source_ids):
            raise ValueError('Question outside source bundle')
        messages = {str(x['id']): x['body'] for x in payload.get('messages', []) if x['role'] == 'user'}
        for observation in self.observations:
            if observation.quote not in messages.get(str(observation.message_id), ''):
                raise ValueError('Invented answer observation')
        previous = {x['body'].strip() for x in payload.get('messages', []) if x['role'] == 'assistant'}
        if self.utterance.strip() in previous:
            raise ValueError('Repeated question')
        names = {x['name'] for x in payload.get('blueprint', {}).get('competencies', [])}
        if names and not set(self.coverage_delta) <= names:
            raise ValueError('Unknown coverage')
        return self


class MockPreparation(MockTurn):
    blueprint: Blueprint


class ReviewEvidence(InputModel):
    message_id: UUID
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=1200)


class ReviewDimension(InputModel):
    name: str = Field(min_length=1, max_length=80)
    score: float = Field(ge=0, le=10, allow_inf_nan=False)
    reason: str = Field(min_length=1, max_length=1200)


class MockReview(InputModel):
    score: float = Field(ge=0, le=10, multiple_of=0.1, allow_inf_nan=False)
    rationale: str = Field(min_length=1, max_length=1500)
    competencies: list[str] = Field(min_length=1, max_length=6)
    dimensions: list[ReviewDimension] = Field(min_length=2, max_length=5)
    evidence: list[ReviewEvidence] = Field(min_length=1, max_length=6)
    shortcomings: list[TrainingShortcoming] = Field(default_factory=list, max_length=6)
    improved_answer: str = Field(default='', max_length=10000)
    explanation: str = Field(default='', max_length=6000)
    limitations: str = Field(max_length=1500)
    practice_candidates: list[dict] = Field(default_factory=list, max_length=2)

    @model_validator(mode='after')
    def coaching(self):
        if self.score < 8 and (not self.shortcomings or not self.improved_answer.strip()):
            raise ValueError('Low score requires coaching')
        return self

    def validate_payload(self, payload):
        bodies = {str(m['id']): m['body'] for m in payload['messages'] if m['role'] == 'user'}
        for evidence in self.evidence:
            body = bodies.get(str(evidence.message_id), '')
            if not 0 <= evidence.start < evidence.end <= len(body) or body[evidence.start:evidence.end] != evidence.quote:
                raise ValueError('Invalid review quote')
        allowed = {x['name'] for x in payload['blueprint']['competencies']}
        if len(set(self.competencies)) != len(self.competencies) or not set(self.competencies) <= allowed:
            raise ValueError('Unknown competency')
        return self


class Explanation(InputModel):
    body: str = Field(min_length=1, max_length=14000)


class ExplainInput(InputModel):
    root_id: UUID
    question: str = Field(min_length=1, max_length=1200)
