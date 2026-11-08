from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from backend.modules.references.schemas import PreviewInput
from backend.core.schemas import InputModel
from backend.core.schemas import PaidConsent

PROMPT_VERSION = "answer_v4"


class AnswerCreate(PreviewInput, PaidConsent):
    preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_config_id: UUID


class GeneralAnswerCreate(PaidConsent):
    question_version_id: UUID
    mode: Literal["general"] = "general"


class BatchAnswerItem(InputModel):
    question_id: UUID
    question_version_id: UUID


class BatchAnswerCreate(PaidConsent):
    items: list[BatchAnswerItem] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def distinct_questions(self):
        if len({item.question_id for item in self.items}) != len(self.items):
            raise ValueError("Duplicate questions")
        return self


class AnswerSection(InputModel):
    kind: Literal["summary", "explanation", "key_points", "pitfall", "follow_up", "code", "limitations"]
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=6000)
    evidence: list[str] = Field(max_length=8)

    @model_validator(mode="after")
    def validate_section(self):
        self.body.encode("utf-8")
        self.title.encode("utf-8")
        if not self.body.strip() or not self.title.strip() or "\x00" in self.body or "\x00" in self.title:
            raise ValueError("Invalid section text")
        if len(set(self.evidence)) != len(self.evidence):
            raise ValueError("Duplicate evidence")
        return self


class AnswerResult(InputModel):
    coverage: Literal["complete", "partial", "insufficient"]
    limitations: str = Field(max_length=2000)
    sections: list[AnswerSection] = Field(max_length=12)

    @model_validator(mode="after")
    def validate_result(self):
        self.limitations.encode("utf-8")
        if "\x00" in self.limitations or sum(len(s.body) for s in self.sections) > 20000:
            raise ValueError("Invalid answer length")
        if self.coverage == "insufficient":
            if self.sections or not self.limitations.strip():
                raise ValueError("Insufficient result must explain without fabricating an answer")
        elif not any(s.kind == "summary" for s in self.sections):
            raise ValueError("An answer requires a summary")
        if self.coverage == "partial" and not self.limitations.strip():
            raise ValueError("Partial answer must state limitations")
        return self


def validate_citations(result: AnswerResult, labels: set[str], *, general=False):
    if any(label not in labels for s in result.sections for label in s.evidence):
        raise ValueError("Unknown evidence label")
    if general and labels:
        raise ValueError("General answers must not claim reference evidence")
    if not general and any(not s.evidence and s.kind not in ("follow_up", "limitations") for s in result.sections):
        raise ValueError("Grounded factual sections require evidence")


class AnswerRevision(InputModel):
    row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    result: AnswerResult

    @model_validator(mode="after")
    def nonempty(self):
        self.reason.encode("utf-8")
        if self.result.coverage == "insufficient" or not self.reason.strip() or "\x00" in self.reason:
            raise ValueError("Revision requires an answer and reason")
        return self


class AnswerAction(InputModel):
    row_version: int = Field(ge=1)
