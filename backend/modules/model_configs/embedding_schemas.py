from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from backend.infrastructure.models.openai_compatible import BaseURL
from backend.core.schemas import InputModel


class EmbeddingConfigInput(InputModel):
    name: str = Field(min_length=1, max_length=80)
    provider: Literal["openai_compatible", "siliconflow"] = "siliconflow"
    base_url: BaseURL = "https://api.siliconflow.cn/v1"
    model: str = Field(default="Qwen/Qwen3-Embedding-0.6B", min_length=1, max_length=200,
                       pattern=r"^[A-Za-z0-9_./:-]+$")
    dimensions: int = Field(default=1024, ge=1, le=2000)
    request_dimensions: bool = True
    is_default: bool = False
    api_key: SecretStr = Field(min_length=8, max_length=512)

    @model_validator(mode="after")
    def legacy_profile(self):
        if self.provider == "siliconflow" and (self.base_url != "https://api.siliconflow.cn/v1"
                or self.model != "Qwen/Qwen3-Embedding-0.6B" or self.dimensions != 1024
                or not self.request_dimensions):
            raise ValueError("legacy SiliconFlow configuration must retain its original profile")
        return self

    @field_validator("name")
    @classmethod
    def name_valid(cls, value):
        value.encode("utf-8")
        if not value.strip() or "\0" in value:
            raise ValueError("invalid name")
        return value.strip()

    @field_validator("api_key")
    @classmethod
    def key_valid(cls, value):
        if value is not None:
            key = value.get_secret_value()
            if not key.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in key):
                raise ValueError("invalid key")
        return value


class EmbeddingConfigUpdate(EmbeddingConfigInput):
    api_key: SecretStr | None = Field(default=None, min_length=8, max_length=512)
    row_version: int = Field(ge=1)
    enabled: bool = True

    @model_validator(mode="after")
    def default_must_be_enabled(self):
        if self.is_default and not self.enabled:
            raise ValueError("a disabled configuration cannot be default")
        return self
