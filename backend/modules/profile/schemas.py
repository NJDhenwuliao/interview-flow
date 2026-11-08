from uuid import UUID
from pydantic import Field, field_validator
from backend.core.schemas import InputModel, PaidConsent


class PersonalData(InputModel):
    age: int | None = Field(default=None, ge=14, le=100)
    work_months: int | None = Field(default=None, ge=0, le=720)
    education: str = Field(default="", max_length=600)
    technical_stack: str = Field(default="", max_length=1500)
    work_experience: str = Field(default="", max_length=2200)
    internships: str = Field(default="", max_length=2200)
    projects: str = Field(default="", max_length=3000)
    open_source: str = Field(default="", max_length=2200)
    learning_goals: str = Field(default="", max_length=1000)

    @field_validator("education", "technical_stack", "work_experience", "internships", "projects", "open_source", "learning_goals")
    @classmethod
    def safe_text(cls, value):
        value.encode('utf-8')
        if '\0' in value:
            raise ValueError('Invalid text')
        return value.strip()

    def training_context(self):
        # Age and contact details do not help technical assessment. Bound the
        # rest to keep grading focused and make outbound scope understandable.
        limits = {"education": 300, "technical_stack": 1200, "work_experience": 1400,
                  "internships": 1400, "projects": 2000, "open_source": 1400, "learning_goals": 600}
        return {"work_months": self.work_months, **{name: getattr(self, name)[:limit] for name, limit in limits.items()}}


class PersonalSave(InputModel):
    row_version: int = Field(ge=0)
    data: PersonalData


class ResumeCreate(PaidConsent):
    asset_ids: list[UUID] = Field(min_length=1, max_length=4)

    @field_validator("asset_ids")
    @classmethod
    def distinct(cls, value):
        if len(set(value)) != len(value):
            raise ValueError('Duplicate images')
        return value


class ResumeResult(InputModel):
    data: PersonalData
    warnings: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("warnings")
    @classmethod
    def bounded(cls, values):
        if any(not value.strip() or len(value) > 500 or '\0' in value for value in values):
            raise ValueError('Invalid warnings')
        return values
