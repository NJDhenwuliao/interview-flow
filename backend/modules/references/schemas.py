"""Bounded text-only technical references; no server-side URL fetching."""
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, field_validator

from backend.core.schemas import InputModel

MAX_REFERENCE_CHARS = 30000
MAX_EVIDENCE_CHARS = 12000
MAX_EVIDENCE_CHUNKS = 8


class ReferenceInput(InputModel):
    title: str = Field(min_length=1, max_length=160)
    raw_text: str = Field(min_length=1, max_length=MAX_REFERENCE_CHARS)
    content_format: Literal["plain", "markdown"] = "markdown"
    source_url: str = Field(default="", max_length=2000)
    source_note: str = Field(default="", max_length=500)
    technology: str = Field(default="", max_length=100)
    tech_version: str = Field(default="", max_length=100)
    license_note: str = Field(default="用户确认有权录入和使用", min_length=1, max_length=500)
    authorization_ack: Literal[True]
    is_demo: bool = False

    @field_validator("raw_text", mode="before")
    @classmethod
    def normalize_body(cls, value):
        if isinstance(value, str):
            return value.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        return value

    @field_validator("title", "raw_text", "license_note", "source_note", "technology", "tech_version")
    @classmethod
    def safe_text(cls, value, info):
        value.encode("utf-8")  # Reject unpaired surrogate escapes before DB/model IO.
        if "\x00" in value or (info.field_name in ("title", "raw_text", "license_note") and not value.strip()):
            raise ValueError("请输入有效文本")
        return value if info.field_name == "raw_text" else value.strip()

    @field_validator("source_url")
    @classmethod
    def safe_url(cls, value):
        value.encode("utf-8")
        value = value.strip()
        if any(ord(ch) < 32 for ch in value):
            raise ValueError("出处链接不能含控制字符")
        if value:
            url = urlsplit(value)
            if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
                raise ValueError("出处只允许不含凭据的 HTTP(S) 链接")
        return value

    def metadata(self):
        return self.model_dump(exclude={"title", "raw_text", "authorization_ack", "is_demo", "row_version"})


class ReferenceUpdate(ReferenceInput):
    row_version: int = Field(ge=1)


class PreviewInput(InputModel):
    reference_ids: list[UUID] = Field(min_length=1, max_length=10)
    technology: str = Field(default="", max_length=100)
    tech_version: str = Field(default="", max_length=100)

    @field_validator("technology", "tech_version")
    @classmethod
    def safe_constraint(cls, value):
        value.encode("utf-8")
        if "\x00" in value:
            raise ValueError("约束不能包含空字符")
        return value.strip()

    @field_validator("reference_ids")
    @classmethod
    def unique_ids(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("参考资料不能重复")
        return sorted(value, key=str)
