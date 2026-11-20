from typing import Annotated
from uuid import UUID
import re
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, SecretStr, field_validator
from backend.core.schemas import InputModel


def speech_url(value: str) -> str:
    """Only the reviewed DashScope protocol, never arbitrary WS/HTTP endpoints."""
    parsed = urlsplit(value)
    host = parsed.hostname or ''
    if (parsed.scheme != 'wss' or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment or parsed.path != '/api-ws/v1/inference'
            or not (host in ('dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com')
                    or re.fullmatch(r'[a-z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com', host))):
        raise ValueError('请填写受支持的百炼实时语音 WSS 地址')
    return f'wss://{host}/api-ws/v1/inference'


SpeechURL = Annotated[str, AfterValidator(speech_url)]
ModelName = Annotated[str, Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_.-]+$')]


class SpeechSave(InputModel):
    row_version: int = Field(ge=0)
    ws_url: SpeechURL = 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'
    api_key: SecretStr | None = Field(default=None, max_length=512)
    asr_model: ModelName = 'paraformer-realtime-v2'
    tts_model: ModelName = 'cosyvoice-v3.5-flash'
    voice: ModelName
    chat_model_id: UUID | None = None
    enabled: bool = True
    @field_validator('api_key')
    @classmethod
    def key_valid(cls, value):
        if value is not None and (not value.get_secret_value().strip() or any(ord(c)<33 for c in value.get_secret_value())):
            raise ValueError('Invalid API key')
        return value


class VoiceConnect(InputModel):
    takeover: bool = False


class VoiceCommand(InputModel):
    epoch: int = Field(ge=0)
    command: Annotated[str, Field(pattern=r'^(pause|resume|finish|text|retry|replay)$')]


class TranscriptCorrection(InputModel):
    epoch: int = Field(ge=1)
    answer_id: UUID
    revision: int = Field(ge=1)
    body: str = Field(min_length=1, max_length=32000)
