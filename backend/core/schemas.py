
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PaidConsent(InputModel):
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_boolean(cls, value):
        if value is not True:
            raise ValueError("explicit consent required")
        return value
