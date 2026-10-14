from uuid import UUID

from pydantic import Field

from backend.core.schemas import PaidConsent


class EmbeddingJobCreate(PaidConsent):
    embedding_config_id: UUID
    config_version: int = Field(ge=1)
    source_row_version: int = Field(ge=1)
