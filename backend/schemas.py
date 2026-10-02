from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginInput(InputModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def email_format(cls, value: str) -> str:
        value = value.strip().lower()
        # This is syntactic validation, not verification of mailbox ownership.
        if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", value):
            raise ValueError("请输入有效邮箱")
        return value

    @field_validator("password")
    @classmethod
    def password_bytes(cls, value: str) -> str:
        if len(value.encode()) > 1024:
            raise ValueError("密码过长")
        return value  # Passwords must never be stripped or normalized.


class RegisterInput(LoginInput):
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("display_name")
    @classmethod
    def name_format(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("请输入昵称")
        return value.strip()


class UserOut(BaseModel):
    id: UUID
    workspace_id: UUID
    display_name: str
    locale: str
    timezone: str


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
