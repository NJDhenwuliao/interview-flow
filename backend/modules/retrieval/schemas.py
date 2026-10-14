from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, model_validator

from backend.core.schemas import PaidConsent
from backend.modules.references.schemas import PreviewInput


class RetrievalPreviewCreate(PreviewInput):
    strategy: Literal["keyword", "vector", "hybrid"] = "keyword"
    embedding_config_id: UUID | None = None
    config_version: int | None = Field(default=None, ge=1)
    consent: StrictBool = False
    allow_keyword_fallback: StrictBool = False

    @model_validator(mode="after")
    def strategy_fields(self):
        if self.strategy == "keyword":
            if self.embedding_config_id is not None or self.config_version is not None or self.consent:
                raise ValueError("Keyword retrieval does not call an embedding model")
        elif self.embedding_config_id is None or self.config_version is None or self.consent is not True:
            raise ValueError("Remote query embedding requires config version and explicit consent")
        return self


class FixedAnswerCreate(PaidConsent):
    preview_id: UUID
    preview_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    model_config_id: UUID
    model_config_version: int = Field(ge=1)
