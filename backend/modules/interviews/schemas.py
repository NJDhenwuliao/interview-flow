"""Bounded contracts for private text interviews; no arbitrary graph input."""
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from backend.core.schemas import InputModel
from backend.modules.library.schemas import LibraryFilter

WORKFLOW = "interview_v1"
POLICY = "interview_policy_v1"
RUBRIC = "interview_rubric_v1"
DIMENSIONS = ("correctness", "coverage", "understanding", "tradeoffs", "expression")


def clean(value: str) -> str:
    value.encode("utf-8")
    if "\0" in value:
        raise ValueError("Null character")
    return value


class InterviewTarget(InputModel):
    role: str = Field(min_length=1, max_length=500)
    company: str = Field(default="", max_length=500)
    employment: Literal["internship", "regular", "unknown"] = "unknown"
    recruitment: Literal["campus", "social", "unknown"] = "unknown"
    required_experience_months: int | None = Field(default=None, ge=0, le=600)
    candidate_experience_months: int | None = Field(default=None, ge=0, le=600)
    description: str = Field(default="", max_length=2000)
    salary_context: str = Field(default="", max_length=500)
    topics: list[str] = Field(default_factory=list, max_length=8)
    _text = field_validator("role", "company", "description", "salary_context")(clean)

    @field_validator("topics")
    @classmethod
    def topics_valid(cls, values):
        if any(not clean(x).strip() or len(x) > 60 for x in values):
            raise ValueError("Invalid topic")
        return list(dict.fromkeys(values))


class InterviewScope(InputModel):
    filters: LibraryFilter = Field(default_factory=LibraryFilter)
    question_id: UUID | None = None
    question_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=200)
    include_automatic: StrictBool = True
    include_demo: StrictBool = True

    @model_validator(mode="after")
    def bounded_set(self):
        if self.question_ids is not None:
            if self.question_id or len(set(self.question_ids)) != len(self.question_ids):
                raise ValueError("Question scope must be distinct and mutually exclusive")
            self.question_ids = sorted(self.question_ids, key=str)
        return self


class InterviewCreate(InputModel):
    target: InterviewTarget
    scope: InterviewScope = Field(default_factory=InterviewScope)
    mode: Literal["training", "simulation"] = "training"
    question_limit: int = Field(default=6, ge=1, le=10)
    followup_limit: int = Field(default=2, ge=0, le=2)
    minutes: int = Field(default=30, ge=5, le=90)
    model_config_id: UUID
    model_config_version: int = Field(ge=1)
    reference_ids: list[UUID] = Field(default_factory=list, max_length=10)
    strategy: Literal["keyword", "hybrid"] = "keyword"
    embedding_config_id: UUID | None = None
    embedding_config_version: int | None = Field(default=None, ge=1)
    allow_keyword_fallback: StrictBool = False
    scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.reference_ids)) != len(self.reference_ids):
            raise ValueError("Duplicate references")
        if self.strategy == "hybrid" and not (
            self.embedding_config_id and self.embedding_config_version
        ):
            raise ValueError("Hybrid requires embedding configuration")
        if self.strategy == "keyword" and (
            self.embedding_config_id or self.embedding_config_version
        ):
            raise ValueError("Keyword needs no embedding")
        if self.scope.question_id and self.question_limit != 1:
            raise ValueError("Single question practice requires limit=1")
        if self.scope.question_ids and self.question_limit > len(self.scope.question_ids):
            raise ValueError("Limit exceeds selected questions")
        return self


class ScopePreview(InputModel):
    scope: InterviewScope = Field(default_factory=InterviewScope)
    reference_ids: list[UUID] = Field(default_factory=list, max_length=10)
    strategy: Literal["keyword", "hybrid"] = "keyword"
    embedding_config_id: UUID | None = None
    embedding_config_version: int | None = Field(default=None, ge=1)


class InterviewAction(InputModel):
    row_version: int = Field(ge=1)
    consent: StrictBool = False
    plan_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ModelBinding(InterviewAction):
    model_config_id: UUID
    model_config_version: int = Field(ge=1)


class InterviewAnswer(InterviewAction):
    body: str = Field(min_length=1, max_length=8000)
    _body = field_validator("body")(clean)

    @field_validator("body")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("Empty answer")
        return value


class InterviewDraft(InputModel):
    row_version: int = Field(default=0, ge=0)
    body: str = Field(max_length=8000)
    _body = field_validator("body")(clean)


class PlanItem(InputModel):
    candidate_id: UUID
    depth: Literal["basic", "principles", "tradeoffs"]
    reason: str = Field(min_length=1, max_length=300)
    _reason = field_validator("reason")(clean)


class InterviewPlan(InputModel):
    items: list[PlanItem] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def distinct(self):
        if len({x.candidate_id for x in self.items}) != len(self.items):
            raise ValueError("Repeated question")
        return self


class AnswerEvidence(InputModel):
    kind: Literal["quote", "omission"]
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    quote: str = Field(default="", max_length=1200)
    _quote = field_validator("quote")(clean)


class DimensionAssessment(InputModel):
    dimension: Literal["correctness", "coverage", "understanding", "tradeoffs", "expression"]
    state: Literal["scored", "insufficient_evidence", "not_applicable"]
    score: StrictInt | None = Field(default=None, ge=0, le=4)
    rationale: str = Field(min_length=1, max_length=1200)
    uncertainty: Literal["low", "medium", "high", "unknown"] = "unknown"
    answer_evidence: list[AnswerEvidence] = Field(default_factory=list, max_length=3)
    references: list[str] = Field(default_factory=list, max_length=8)
    _rationale = field_validator("rationale")(clean)

    @model_validator(mode="after")
    def score_state(self):
        if (self.state == "scored") != (self.score is not None):
            raise ValueError("Score/state mismatch")
        self.references = list(dict.fromkeys(self.references))
        return self


class EvaluationResult(InputModel):
    assessments: list[DimensionAssessment] = Field(max_length=5)
    suggested_action: Literal["follow_up", "next_question", "finish"] = "next_question"
    follow_up: str = Field(default="", max_length=2000)
    follow_up_references: list[str] = Field(default_factory=list, max_length=8)
    limitations: str = Field(default="", max_length=2000)
    _text = field_validator("follow_up", "limitations")(clean)

    @model_validator(mode="after")
    def distinct(self):
        if len({x.dimension for x in self.assessments}) != len(self.assessments):
            raise ValueError("Duplicate dimension")
        if self.suggested_action == "follow_up" and not self.follow_up.strip():
            raise ValueError("Follow-up text required")
        return self


class TrainingAssessment(DimensionAssessment):
    score: StrictInt | None = Field(default=None, ge=0, le=10)
    basis: Literal["model_knowledge", "reference", "answer_text"]


class TrainingShortcoming(InputModel):
    issue: str = Field(min_length=1, max_length=500)
    why: str = Field(min_length=1, max_length=800)
    improvement: str = Field(min_length=1, max_length=1000)
    _text = field_validator("issue", "why", "improvement")(clean)

    @model_validator(mode="after")
    def nonempty(self):
        if not all(value.strip() for value in (self.issue, self.why, self.improvement)):
            raise ValueError("Empty coaching feedback")
        return self


class TrainingEvaluationResult(InputModel):
    score_scale: Literal[10] = 10
    assessments: list[TrainingAssessment] = Field(min_length=5, max_length=5)
    overall_score: float = Field(ge=0, le=10, allow_inf_nan=False, multiple_of=0.1)
    overall_rationale: str = Field(min_length=1, max_length=1500)
    shortcomings: list[TrainingShortcoming] = Field(default_factory=list, max_length=6)
    improved_answer: str = Field(default="", max_length=6000)
    suggested_action: Literal["follow_up", "next_question"] = "next_question"
    follow_up: str = Field(default="", max_length=2000)
    follow_up_references: list[str] = Field(default_factory=list, max_length=8)
    limitations: str = Field(default="", max_length=2000)
    _text = field_validator("overall_rationale", "improved_answer", "follow_up", "limitations")(clean)

    @field_validator("overall_score", mode="before")
    @classmethod
    def numeric_score(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Score must be numeric")
        return value

    @model_validator(mode="after")
    def coaching_required(self):
        if {a.dimension for a in self.assessments} != set(DIMENSIONS):
            raise ValueError("Five distinct dimensions required")
        if not self.overall_rationale.strip() or not any(a.state == "scored" for a in self.assessments):
            raise ValueError("Overall score requires an actual assessment")
        if self.overall_score < 8 and (not self.shortcomings or not self.improved_answer.strip()):
            raise ValueError("Below 8 requires shortcomings and an improved answer")
        if self.suggested_action == "follow_up" and not self.follow_up.strip():
            raise ValueError("Follow-up text required")
        return self


def validate_training_evaluation(result: TrainingEvaluationResult, body: str, labels: set[str], kind: str):
    """Verify provenance and exact quotations, without treating a source as required for scoring."""
    for assessment in result.assessments:
        if not assessment.rationale.strip():
            raise ValueError("Empty assessment")
        if assessment.basis == "reference":
            if not assessment.references:
                raise ValueError("Reference basis needs real citations")
        elif assessment.references:
            raise ValueError("Only reference-based assessments may cite references")
        if assessment.dimension == "expression":
            if assessment.basis != "answer_text":
                raise ValueError("Expression is based on the user's answer")
        elif assessment.basis == "answer_text":
            raise ValueError("Technical judgments need model knowledge or references")
        if any(label not in labels for label in assessment.references):
            raise ValueError("Reference outside evidence bundle")
        if assessment.state == "scored" and not assessment.answer_evidence:
            raise ValueError("Score needs a quote or an explicit omission")
        for quote in assessment.answer_evidence:
            if quote.kind == "omission":
                if quote.start is not None or quote.end is not None or quote.quote:
                    raise ValueError("Omission is not a fabricated quote")
            elif (quote.start is None or quote.end is None or not 0 <= quote.start < quote.end <= len(body)
                  or body[quote.start:quote.end] != quote.quote):
                raise ValueError("Invalid Unicode answer quote")
    if any(label not in labels for label in result.follow_up_references):
        raise ValueError("Follow-up outside evidence bundle")
    return result


class ReportSuggestion(InputModel):
    text: str = Field(min_length=1, max_length=800)
    assessment_ids: list[UUID] = Field(min_length=1, max_length=5)
    _text = field_validator("text")(clean)


class ReportResult(InputModel):
    suggestions: list[ReportSuggestion] = Field(max_length=5)
    limitations: str = Field(default="", max_length=2000)
    _text = field_validator("limitations")(clean)


def validate_evaluation(result: EvaluationResult, body: str, labels: set[str], kind: str):
    """Existence/position checks are not a claim of factual correctness."""
    for assessment in result.assessments:
        if any(x not in labels for x in assessment.references):
            raise ValueError("Reference outside evidence bundle")
        if assessment.state == "scored":
            if not assessment.answer_evidence:
                raise ValueError("Scored assessment needs answer evidence")
            if assessment.dimension != "expression" and not assessment.references:
                raise ValueError("Technical assessment needs references")
            if assessment.dimension == "tradeoffs" and kind not in ("scenario", "system_design", "coding"):
                raise ValueError("Tradeoffs not applicable to this question")
        for quote in assessment.answer_evidence:
            if quote.kind == "omission":
                if quote.start is not None or quote.end is not None or quote.quote:
                    raise ValueError("Omission is not a fabricated quote")
            elif (quote.start is None or quote.end is None
                  or not 0 <= quote.start < quote.end <= len(body)
                  or body[quote.start:quote.end] != quote.quote):
                raise ValueError("Invalid Unicode answer quote")
    if any(x not in labels for x in result.follow_up_references):
        raise ValueError("Follow-up outside evidence bundle")
    # Without technical evidence only a neutral clarification is permitted.
    if result.suggested_action == "follow_up" and not result.follow_up_references:
        result.follow_up = "请进一步说明你刚才回答中的思路、适用条件和理由。"
    return result
