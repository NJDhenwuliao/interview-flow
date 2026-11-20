from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, field_validator

from backend.core.schemas import InputModel


class PracticeChoice(InputModel):
    root_id: UUID
    review_id: UUID
    criterion: Literal["recovery", "tradeoff", "measurement", "original"]
    action: Literal["open", "save", "dismiss"]


class PracticeDraft(InputModel):
    row_version: int = Field(ge=1)
    body: str = Field(max_length=8000)
    assistance: int = Field(default=0, ge=0, le=3)

    @field_validator("body")
    @classmethod
    def reject_null(cls, body: str):
        if "\x00" in body:
            raise ValueError("Invalid answer text")
        return body


class PracticeSubmit(PracticeDraft):
    retry: StrictBool = False
