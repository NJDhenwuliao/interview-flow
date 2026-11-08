"""User-owned OpenAI-compatible chat and vision model configurations."""

from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from backend.core.schemas import InputModel
from backend.infrastructure.models.openai_compatible import BaseURL


class DefaultSelection(InputModel):
    row_version: int = Field(ge=1)


class ModelInput(InputModel):
    purpose: Literal["chat", "vision", "answer"] = "chat"
    recognition_mode: Literal["multimodal", "openai_ocr", "paddleocr", "mistral_ocr"] = "multimodal"
    ocr_prompt: str = Field(default="OCR:", min_length=1, max_length=1000)
    json_mode: bool = True
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["openai_compatible", "deepseek"] = "deepseek"
    base_url: BaseURL = "https://api.deepseek.com"
    model: str = Field(default="deepseek-chat", min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_./:-]+$")
    api_key: SecretStr = Field(min_length=8, max_length=512)
    is_default: bool = False

    @model_validator(mode="after")
    def compatible_provider(self):
        if self.recognition_mode != "multimodal" and self.purpose != "vision":
            raise ValueError("OCR protocols are only available for image recognition")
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

    @field_validator("ocr_prompt")
    @classmethod
    def ocr_prompt_valid(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("invalid OCR instruction")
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
