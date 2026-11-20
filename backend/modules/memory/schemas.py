from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator
from backend.core.schemas import InputModel


class MemoryInput(InputModel):
    kind: Literal['fact', 'preference', 'goal', 'observation'] = 'preference'
    topic: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=1800)
    state: Literal['active', 'inactive', 'needs_review', 'superseded'] = 'active'
    pinned: bool = False
    locked: bool = True

    @field_validator('topic', 'content')
    @classmethod
    def nonempty(cls, value):
        if not value.strip() or '\0' in value:
            raise ValueError('Invalid memory text')
        return value.strip()


class MemoryEdit(MemoryInput):
    row_version: int = Field(ge=1)


class MemorySettings(InputModel):
    revision: int = Field(ge=1)
    use_profile: bool
    use_memory: bool
    auto_record: bool


class ExtractedMemory(InputModel):
    kind: Literal['fact', 'preference', 'goal', 'observation']
    topic: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=1800)
    source_id: UUID
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=1200)
    progress: Literal['', 'needs_practice', 'improving', 'demonstrated'] = ''


class MemoryExtraction(InputModel):
    items: list[ExtractedMemory] = Field(default_factory=list, max_length=12)

    def validate_sources(self, sources):
        allowed = {str(s['id']): s['body'] for s in sources}
        for item in self.items:
            body = allowed.get(str(item.source_id), '')
            if not 0 <= item.start < item.end <= len(body) or body[item.start:item.end] != item.quote:
                raise ValueError('Invalid memory evidence')
        return self
