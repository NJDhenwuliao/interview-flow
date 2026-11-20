from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


from backend.core.schemas import InputModel


class SourceInput(InputModel):
    title: str = Field(min_length=1, max_length=120)
    raw_text: str = Field(min_length=1, max_length=20000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("请输入标题")
        return value.strip()

    @field_validator("raw_text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("正文不能为空或包含空字符")
        return value.replace("\r\n", "\n").replace("\r", "\n")

class SourceCreate(SourceInput):
    authorization_ack: Literal[True]
    is_demo: bool = False
    allow_duplicate: bool = False

class SourceUpdate(SourceInput):
    row_version: int = Field(ge=1)

class SourceSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    row_version: int
    version_no: int
    is_demo: bool
    source_type: Literal["manual", "upload", "authorized_api", "permitted_web"] = "manual"
    source_platform: str | None = None
    canonical_url: str | None = None
    status: Literal["saved"] = "saved"

class SourceDetail(SourceSummary):
    raw_text: str

class SourcePage(BaseModel):
    items: list[SourceSummary]
    total: int
    page: int
    page_size: int

class VersionSummary(BaseModel):
    id: UUID
    version_no: int
    title_snapshot: str
    created_at: datetime
