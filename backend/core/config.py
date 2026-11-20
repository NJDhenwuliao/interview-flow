"""Read process configuration explicitly; never reuse the migration credentials."""

from dataclasses import dataclass, field
import os
from backend.core.paths import PROJECT_ROOT

from sqlalchemy import URL


@dataclass(frozen=True)
class Settings:
    environment: str = "development"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "InterviewFlow"
    db_user: str = "interviewflow_app"
    db_password: str | None = field(default=None, repr=False)
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = field(default=None, repr=False)
    model_encryption_key: str | None = field(default=None, repr=False)
    livekit_url: str = ''
    livekit_api_key: str | None = field(default=None, repr=False)
    livekit_api_secret: str | None = field(default=None, repr=False)
    redis_tls: bool = False
    session_days: int = 14
    allowed_origins: tuple[str, ...] = (
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:8000", "http://127.0.0.1:8000",
    )
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "testserver")
    max_body_bytes: int = 131072
    upload_root: str = str(PROJECT_ROOT / "uploads")
    # Chosen per deployment. Neither queue data nor user content is stored here.
    redis_prefix: str = "interviewflow:development:v1:rate"

    @property
    def secure_cookie(self) -> bool:
        return self.environment == "production"

    @property
    def cookie_name(self) -> str:
        return "__Host-interviewflow_session" if self.secure_cookie else "interviewflow_session"

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg", username=self.db_user, password=self.db_password,
            host=self.db_host, port=self.db_port, database=self.db_name,
            query={"connect_timeout": "5"},
        )

    def validate(self) -> None:
        if self.environment not in {"development", "production", "test"}:
            raise ValueError("APP_ENV must be development, production or test")
        if self.db_user != "interviewflow_app" or not self.db_password:
            raise ValueError("Set APP_DB_PASSWORD for interviewflow_app; do not use postgres")
        if not 1 <= self.session_days <= 30:
            raise ValueError("SESSION_DAYS must be between 1 and 30")
        if not self.allowed_origins or any("*" in origin for origin in self.allowed_origins):
            raise ValueError("APP_ORIGINS must contain explicit origins, not wildcards")
        if self.secure_cookie and any(not origin.startswith("https://") for origin in self.allowed_origins):
            raise ValueError("Production requires HTTPS APP_ORIGINS")
        if not self.allowed_hosts or "*" in self.allowed_hosts:
            raise ValueError("APP_HOSTS must contain explicit hostnames")

    @classmethod
    def from_env(cls) -> "Settings":
        from backend.core.local_voice import local_voice_settings
        voice = local_voice_settings()
        defaults = cls()
        environment = os.getenv("APP_ENV", "development")
        return cls(
            environment=environment,
            db_host=os.getenv("APP_DB_HOST", "localhost"),
            db_port=int(os.getenv("APP_DB_PORT", "5432")),
            db_name=os.getenv("APP_DB_NAME", "InterviewFlow"),
            db_user=os.getenv("APP_DB_USER", "interviewflow_app"),
            db_password=os.getenv("APP_DB_PASSWORD"),
            redis_host=os.getenv("REDIS_HOST", "localhost"),
            redis_port=int(os.getenv("REDIS_PORT", "6379")),
            redis_db=int(os.getenv("REDIS_DB", "0")),
            redis_password=os.getenv("REDIS_PASSWORD"),
            model_encryption_key=os.getenv("MODEL_ENCRYPTION_KEY"),
            livekit_url=os.getenv('LIVEKIT_URL', voice.get('LIVEKIT_URL','')),
            livekit_api_key=os.getenv('LIVEKIT_API_KEY', voice.get('LIVEKIT_API_KEY')),
            livekit_api_secret=os.getenv('LIVEKIT_API_SECRET', voice.get('LIVEKIT_API_SECRET')),
            upload_root=os.getenv("UPLOAD_ROOT", defaults.upload_root),
            redis_tls=os.getenv("REDIS_TLS", "false").lower() == "true",
            session_days=int(os.getenv("SESSION_DAYS", "14")),
            allowed_origins=tuple(x.strip().rstrip("/") for x in os.getenv(
                "APP_ORIGINS", ",".join(defaults.allowed_origins)).split(",") if x.strip()),
            allowed_hosts=tuple(x.strip() for x in os.getenv(
                "APP_HOSTS", ",".join(defaults.allowed_hosts)).split(",") if x.strip()),
            redis_prefix=f"interviewflow:{environment}:v1:rate",
        )
