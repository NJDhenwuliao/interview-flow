from typing import Literal
from pydantic import Field
from backend.core.schemas import InputModel


class LinkCreate(InputModel):
    share_text: str = Field(min_length=1, max_length=6000)
    authorization_ack: Literal[True]
    mode: Literal['automatic', 'review'] = 'automatic'


class LinkAction(InputModel):
    row_version: int = Field(ge=1)
    action: Literal['retry', 'connect', 'cancel', 'disconnect']


class AcquiredPost(InputModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default='', max_length=20000)
    canonical_url: str = Field(max_length=4096)
    external_id: str = Field(min_length=1, max_length=100)
    image_count: int = Field(ge=0, le=10)
    published_at: str | None = None
    parser_version: Literal['link-v1'] = 'link-v1'
