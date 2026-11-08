"""Bounded learning commands; identity, time and scheduler outputs are server-owned."""
from datetime import date as Date
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, field_validator, model_validator
from backend.core.schemas import InputModel
from backend.modules.library.schemas import LibraryFilter

Assessment = Literal["unstudied", "review_needed", "basic_mastery"]
Grade = Literal["not_recalled", "partial", "independent"]


class LearningQuestionFilter(LibraryFilter):
    tab: Literal["favorites", "all"] = "favorites"


class LearningSelectionFilter(LibraryFilter):
    tab: Literal['reviews','favorites'] = 'reviews'
    view: Literal['due','today','future','paused','blocked'] = 'due'


class LearningNoteFilter(LibraryFilter):
    question_id: UUID | None = None


class LearningReviewFilter(LibraryFilter):
    view: Literal["due", "today", "future", "paused", "blocked"] = "due"


class StateInput(InputModel):
    question_version_id: UUID
    row_version: int = Field(ge=0)
    is_favorite: StrictBool | None = None
    self_assessment: Assessment | None = None

    @model_validator(mode="after")
    def change(self):
        if self.is_favorite is None and self.self_assessment is None:
            raise ValueError("No change")
        return self


class NoteCreate(InputModel):
    question_id: UUID
    question_version_id: UUID
    body: str = Field(min_length=1, max_length=8000)
    answer_version_id: UUID | None = None

    @field_validator("body")
    @classmethod
    def clean(cls, value):
        value.encode("utf-8")
        if "\0" in value or not value.strip():
            raise ValueError("Invalid note")
        return value


class VersionInput(InputModel):
    row_version: int = Field(ge=1)


class NoteUpdate(VersionInput):
    body: str = Field(min_length=1, max_length=8000)
    convert_to_question: StrictBool = False
    _clean = field_validator("body")(NoteCreate.clean.__func__)


class ScheduleInput(InputModel):
    date: Date | None = None


class ReviewCreate(ScheduleInput):
    question_id: UUID
    question_version_id: UUID
    auto_continue: StrictBool = True


class ReviewAction(VersionInput, ScheduleInput):
    auto_continue: StrictBool | None = None
    question_version_id: UUID | None = None


class ReviewStart(VersionInput):
    answer_version_id: UUID | None = None
    restart: StrictBool = False


class ReviewComplete(VersionInput):
    task_row_version: int = Field(ge=1)
    recall_grade: Grade
    used_hint: StrictBool | None
    allow_without_reference: StrictBool = False
    self_assessment: Assessment | None = None


class InterviewReviewItem(InputModel):
    item_id: UUID
    assessment_id: UUID | None = None


class InterviewReviews(ScheduleInput):
    items: list[InterviewReviewItem] = Field(min_length=1, max_length=10)
    auto_continue: StrictBool = True

    @model_validator(mode="after")
    def distinct(self):
        if len({(x.item_id, x.assessment_id) for x in self.items}) != len(self.items):
            raise ValueError("Duplicate source")
        return self
