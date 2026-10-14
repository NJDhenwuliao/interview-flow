"""Version-pinned study requests. Clients never supply arbitrary model messages."""
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, field_validator, model_validator

from backend.core.schemas import InputModel

Mode = Literal["grounded", "general"]
Intent = Literal["explain", "example", "compare", "custom"]


def valid_text(value: str) -> str:
    value.encode("utf-8")
    if not value.strip() or "\0" in value:
        raise ValueError("Invalid text")
    return value


class StudyAnchor(InputModel):
    question_id: UUID
    question_version_id: UUID
    anchor_kind: Literal["question_title", "answer_section", "question_whole", "answer_section_whole"]
    answer_version_id: UUID | None = None
    answer_section_id: UUID | None = None
    start_cp: int | None = Field(default=None, ge=0)
    end_cp: int | None = Field(default=None, ge=1)
    selected_text: str | None = Field(default=None, max_length=600)

    @model_validator(mode="after")
    def anchor(self):
        answer = self.anchor_kind.startswith("answer")
        whole = self.anchor_kind.endswith("whole")
        if answer != bool(self.answer_version_id and self.answer_section_id):
            raise ValueError("Invalid answer anchor")
        if not answer and (self.answer_version_id or self.answer_section_id):
            raise ValueError("Unexpected answer anchor")
        if whole:
            if any(x is not None for x in (self.start_cp, self.end_cp, self.selected_text)):
                raise ValueError("Whole anchor has no selection")
        elif (self.start_cp is None or self.end_cp is None or self.end_cp <= self.start_cp
              or self.end_cp - self.start_cp > 600 or not self.selected_text
              or len(self.selected_text) != self.end_cp - self.start_cp):
            raise ValueError("Invalid selection")
        if self.selected_text is not None:
            valid_text(self.selected_text)
        return self


class StudyPreviewInput(InputModel):
    row_version: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=1200)
    intent: Intent = "custom"
    mode: Mode = "grounded"
    reference_ids: list[UUID] = Field(default_factory=list, max_length=10)
    model_config_id: UUID
    model_config_version: int = Field(ge=1)
    retry_job_id: UUID | None = None
    _text = field_validator("question")(valid_text)

    @model_validator(mode="after")
    def references(self):
        if len(set(self.reference_ids)) != len(self.reference_ids):
            raise ValueError("Duplicate references")
        if self.mode == "general" and self.reference_ids:
            raise ValueError("General mode must not imply sources")
        return self


class StudySend(InputModel):
    row_version: int = Field(ge=1)
    preview_id: UUID
    preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    consent: StrictBool

    @field_validator("consent")
    @classmethod
    def agreed(cls, value):
        if not value:
            raise ValueError("Consent required")
        return value


class StudyVersion(InputModel):
    row_version: int = Field(ge=1)


class StudyDelete(StudyVersion):
    impact_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


class StudyNote(StudyVersion):
    body: str = Field(min_length=1, max_length=8000)
    _text = field_validator("body")(valid_text)


class StudySection(InputModel):
    kind: Literal["explanation", "example", "comparison", "interview_expression", "code", "limitations"]
    title: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=6000)
    evidence: list[str] = Field(default_factory=list, max_length=6)
    _text = field_validator("title", "body")(valid_text)


class StudyResult(InputModel):
    status: Literal["answered", "partial", "insufficient"]
    mode: Mode
    sections: list[StudySection] = Field(max_length=6)
    limitations: str = Field(default="", max_length=1200)
    suggested_questions: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def bounded(self):
        if sum(len(s.body) for s in self.sections) + len(self.limitations) > 6000:
            raise ValueError("Response exceeds budget")
        if self.status == "insufficient":
            if self.sections or not self.limitations.strip():
                raise ValueError("Insufficient response must explain its limitation")
        elif not self.sections:
            raise ValueError("Empty response")
        for question in self.suggested_questions:
            valid_text(question)
            if len(question) > 200:
                raise ValueError("Suggestion too long")
        if "\0" in self.limitations:
            raise ValueError("Invalid limitations")
        return self

    def validate_evidence(self, mode: str, labels: set[str]) -> None:
        if self.mode != mode:
            raise ValueError("Mode changed")
        for section in self.sections:
            if len(set(section.evidence)) != len(section.evidence):
                raise ValueError("Repeated evidence")
            if any(label not in labels for label in section.evidence):
                raise ValueError("Invented evidence")
            if mode == "general" and section.evidence:
                raise ValueError("General explanation has no verified sources")
            if mode == "grounded" and section.kind not in ("limitations",) and not section.evidence:
                raise ValueError("Grounded explanation needs evidence")
