from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from backend.core.schemas import InputModel

Kind = Literal["concept", "scenario", "coding", "system_design", "behavioral"]
Employment = Literal["internship", "regular", "unknown"]
Recruitment = Literal["campus", "social", "unknown"]
Origin = Literal["directly_asked", "author_suggestion", "hearsay", "uncertain"]


def clean_label(value: str) -> str:
    value = value.strip()
    if not value or "\x00" in value:
        raise ValueError("label must not be empty")
    return value


class LibraryFilter(InputModel):
    page: int = Field(default=1, ge=1, le=100000)
    search: str = Field(default="", max_length=120)
    company_id: UUID | None = None
    role_id: UUID | None = None
    employment: Employment | None = None
    recruitment: Recruitment | None = None
    kind: Kind | None = None
    topic: str | None = Field(default=None, max_length=60)
    origin: Origin | None = None
    demo: bool | None = None

    @field_validator("search", "topic")
    @classmethod
    def no_nul(cls, value):
        if value is not None and "\x00" in value:
            raise ValueError("null character not allowed")
        return value


class TermCreate(InputModel):
    kind: Literal["company", "role"]
    name: str = Field(min_length=1, max_length=500)
    _name = field_validator("name")(clean_label)


class ChangeInput(InputModel):
    row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    _reason = field_validator("reason")(clean_label)


class QuestionEdit(ChangeInput):
    title: str = Field(min_length=1, max_length=2000)
    question_kind: Kind
    topic_labels: list[str] = Field(default_factory=list, max_length=20)
    _title = field_validator("title")(clean_label)

    @field_validator("topic_labels")
    @classmethod
    def topics(cls, values):
        result = list(dict.fromkeys(clean_label(v) for v in values))
        if any(len(v)>60 for v in result):
            raise ValueError("topic label too long")
        return result


class ClassificationEdit(ChangeInput):
    occurrence_id: UUID
    classification_version: int = Field(ge=0)
    company_id: UUID | None = None
    role_id: UUID | None = None
    employment: Employment = "unknown"
    recruitment: Recruitment = "unknown"


class MergeInput(ChangeInput):
    source_question_id: UUID
    source_row_version: int = Field(ge=1)
    learning_revision: int | None = Field(default=None, ge=1)
    allow_unavailable_answer_notes: bool = False


class WithdrawInput(ChangeInput):
    pass
