"""Versioned extraction contract. Evidence offsets use Unicode code points, not UTF-16."""

from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator

from .schemas import InputModel
from .openai_compatible import BaseURL

SCHEMA_VERSION = 1
PROMPT_VERSION = "interview-extraction-v1"


class ModelInput(InputModel):
    purpose: Literal["chat", "vision"] = "chat"
    json_mode: bool = True
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["openai_compatible", "deepseek"] = "deepseek"
    base_url: BaseURL = "https://api.deepseek.com"
    model: str = Field(default="deepseek-chat", min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_./:-]+$")
    api_key: SecretStr = Field(min_length=8, max_length=512)
    is_default: bool = False

    @model_validator(mode="after")
    def compatible_provider(self):
        if self.purpose == "vision" and self.provider != "openai_compatible":
            raise ValueError("vision requires an OpenAI-compatible multimodal model")
        if self.provider == "deepseek" and (self.base_url != "https://api.deepseek.com"
                                             or self.model != "deepseek-chat"):
            raise ValueError("legacy DeepSeek configuration must use its original endpoint and model")
        return self

    @field_validator("name")
    @classmethod
    def name_valid(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("invalid name")
        return value.strip()

    @field_validator("api_key")
    @classmethod
    def key_valid(cls, value):
        if value is None:
            return value
        key = value.get_secret_value()
        if not key.isascii() or any(c.isspace() for c in key) or "\x00" in key:
            raise ValueError("invalid key")
        return value


class ModelUpdate(ModelInput):
    api_key: SecretStr | None = Field(default=None, min_length=8, max_length=512)
    row_version: int = Field(ge=1)
    enabled: bool = True

    @field_validator("api_key")
    @classmethod
    def optional_key(cls, value):
        return value


class PaidConsent(InputModel):
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_boolean(cls, value):
        if value is not True:
            raise ValueError("explicit consent required")
        return value


class ExtractionCreate(PaidConsent):
    model_config_id: UUID
    source_row_version: int = Field(ge=1)


class EvidenceField(InputModel):
    value: str | None = Field(default=None, max_length=500)
    evidence: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def paired(self):
        if self.value is not None and (not self.value.strip() or not self.evidence.strip()):
            raise ValueError("non-null fields require evidence")
        if self.value is None and self.evidence:
            raise ValueError("unknown fields must not invent evidence")
        return self


class ExtractedQuestion(InputModel):
    text: str = Field(min_length=1, max_length=2000)
    evidence: str = Field(min_length=1, max_length=3000)
    origin: Literal["directly_asked", "author_suggestion", "hearsay", "uncertain"] = "uncertain"
    kind: Literal["concept", "scenario", "coding", "system_design", "behavioral"] = "concept"

    @field_validator("text", "evidence")
    @classmethod
    def not_blank(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("text and evidence must not be blank")
        return value


class ExtractedRound(InputModel):
    label: EvidenceField = Field(default_factory=EvidenceField)
    interview_date: EvidenceField = Field(default_factory=EvidenceField)
    questions: list[ExtractedQuestion] = Field(default_factory=list, max_length=50)


class ExtractedCase(InputModel):
    company: EvidenceField = Field(default_factory=EvidenceField)
    role: EvidenceField = Field(default_factory=EvidenceField)
    employment: EvidenceField = Field(default_factory=EvidenceField)
    recruitment: EvidenceField = Field(default_factory=EvidenceField)
    candidate_experience: EvidenceField = Field(default_factory=EvidenceField)
    required_experience: EvidenceField = Field(default_factory=EvidenceField)
    salary: EvidenceField = Field(default_factory=EvidenceField)
    rounds: list[ExtractedRound] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def employment_value(self):
        if self.employment.value not in (None, "internship", "regular"):
            raise ValueError("employment must be internship, regular or null")
        return self


class ExtractionResult(InputModel):
    schema_version: Literal[1] = 1
    is_interview: bool
    reason: str = Field(default="", max_length=1000)
    cases: list[ExtractedCase] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def bounded(self):
        if not self.is_interview and self.cases:
            raise ValueError("non-interview must have no cases")
        count = sum(len(r.questions) for c in self.cases for r in c.rounds)
        if count > 100:
            raise ValueError("at most 100 questions")
        if len(self.model_dump_json().encode()) > 100000:
            raise ValueError("extraction exceeds review size limit")
        return self


class ReviewInput(InputModel):
    row_version: int = Field(ge=1)
    action: Literal["draft", "approve", "reject"]
    result: ExtractionResult


def validate_evidence(result: ExtractionResult, source: str) -> None:
    """Membership is necessary, not a proof of semantic entailment; human review is required."""
    def visit(value):
        if isinstance(value, dict):
            evidence = value.get("evidence")
            if evidence and (not evidence.strip() or evidence not in source):
                raise ValueError("证据必须是当前原文中的连续片段")
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
        elif isinstance(value, str) and "\x00" in value:
            raise ValueError("内容不能包含空字符")
    visit(result.model_dump())


def question_count(result: ExtractionResult) -> int:
    return sum(len(r.questions) for c in result.cases for r in c.rounds)
