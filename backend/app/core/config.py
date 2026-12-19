from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_DEFAULT_SESSION_SECRET = "dev-insecure-change-me-in-production"  # noqa: S105


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    Strictly local/air-gapped: no cloud LLM provider credentials or endpoints.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Hotel Copilot API"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"

    database_url: str = "postgresql+asyncpg://hotel:hotel@localhost:5432/hotel"
    redis_url: str = "redis://localhost:6379/0"

    llama_embed_url: str = "http://localhost:8081"
    llama_chat_url: str = "http://localhost:8082"
    embedding_dim: int = 1024
    embedding_timeout_seconds: float = 30.0
    chat_timeout_seconds: float = 90.0
    # Local multimodal llama-server (e.g. Qwen3-VL with --mmproj) used to read ID documents.
    llama_vision_url: str = "http://localhost:8083"
    vision_timeout_seconds: float = 120.0
    max_scan_image_mb: int = 10
    # Days after check-out (or cancellation / no show) before a guest's identity data is
    # deleted. Set it with your privacy consultant; the document image is never stored.
    guest_registration_retention_days: int = Field(default=30, ge=1)

    session_secret: str = Field(default=_DEV_DEFAULT_SESSION_SECRET, min_length=16)
    session_cookie_name: str = "hotel_session"
    csrf_cookie_name: str = "hotel_csrf"
    session_cookie_secure_override: bool | None = None
    session_ttl_hours: int = 12

    @field_validator("session_cookie_secure_override", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    login_rate_limit_max_attempts: int = 5
    login_rate_limit_window_seconds: int = 60
    login_ip_rate_limit_max_attempts: int = 20

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    upload_dir: str = "./uploads"
    max_upload_mb: int = 25

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure_override is not None:
            return self.session_cookie_secure_override
        return self.app_env == "production"

    def validate_production_safety(self) -> None:
        if self.app_env == "production" and (
            self.session_secret == _DEV_DEFAULT_SESSION_SECRET or len(self.session_secret) < 32
        ):
            raise RuntimeError(
                "SESSION_SECRET must be set to a random value of at least 32 characters "
                "when APP_ENV=production."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
