import re
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


from backend.core.schemas import InputModel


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
