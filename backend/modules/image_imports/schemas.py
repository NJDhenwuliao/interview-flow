"""Image import v1: immutable recognition batches and explicit external consent."""
from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator, model_validator
from backend.core.schemas import InputModel
from backend.core.schemas import PaidConsent


class RecognitionResult(InputModel):
    schema_version: Literal[1] = 1
    text: str = Field(max_length=20000)
    warnings: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("text")
    @classmethod
    def valid_text(cls, value):
        if "\x00" in value:
            raise ValueError("invalid text")
        return value.strip()

    @field_validator("warnings")
    @classmethod
    def valid_warnings(cls, value):
        if any(not x.strip() or len(x) > 300 or "\x00" in x for x in value):
            raise ValueError("invalid warning")
        return value


class ImageImportCreate(PaidConsent):
    title: str = Field(min_length=1, max_length=120)
    asset_ids: list[UUID] = Field(min_length=1, max_length=10)
    vision_config_id: UUID
    chat_config_id: UUID
    vision_config_version: int = Field(ge=1)
    chat_config_version: int = Field(ge=1)
    mode: Literal["automatic", "review"] = "automatic"
    supplemental_text: str = Field(default="", max_length=5000)
    is_demo: bool = False
    authorization_ack: Literal[True]
    same_post_ack: Literal[True]

    @field_validator("authorization_ack", "same_post_ack", mode="before")
    @classmethod
    def true_boolean(cls, value):
        if value is not True:
            raise ValueError("explicit acknowledgement required")
        return value

    @model_validator(mode="after")
    def bounded(self):
        if not self.title.strip() or "\x00" in self.title + self.supplemental_text:
            raise ValueError("invalid text")
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("duplicate image")
        return self


class ImageRetry(PaidConsent):
    row_version: int = Field(ge=1)


class PublicationRetry(InputModel):
    row_version: int = Field(ge=1)
