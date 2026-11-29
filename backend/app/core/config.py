"""Runtime configuration from environment variables (and an optional .env file)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.i18n import Locale

Environment = Literal["development", "production", "test"]
AiProviderName = Literal["ollama", "none"]


class Settings(BaseSettings):
    """All runtime settings. Secrets are `SecretStr` so they never end up in logs or reprs."""

    # Host development reads the repository's .env (cwd = backend/); containers get real env vars.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore", frozen=True
    )

    # Display name. The internal code name stays `mizan` (Compose, DB roles, cookie, env vars).
    platform_name_en: str = "Athar"
    platform_name_ar: str = "أثر"
    environment: Environment = "development"
    enabled_modules: str = "*"
    locale_default: Locale = "ar"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    database_url: str
    secret_key: SecretStr = Field(min_length=32)
    encryption_key: SecretStr

    session_ttl_minutes: int = Field(default=480, ge=5, le=1440)
    cookie_secure: bool = False
    lockout_threshold: int = Field(default=5, ge=1)
    lockout_minutes: int = Field(default=15, ge=1)

    admin_username: str = "admin"
    admin_password: SecretStr | None = None
    demo_password: SecretStr | None = None

    ai_provider: AiProviderName = "ollama"
    ollama_base_url: str = "http://host.docker.internal:11434"
    ai_timeout_s: float = Field(default=60.0, gt=0, le=600)

    retention_days_samples: int = Field(default=30, ge=1)
    retention_days_audit: int = Field(default=1825, ge=1)

    worker_poll_interval_s: float = Field(default=1.0, gt=0)
    job_lease_seconds: int = Field(default=900, ge=30)

    @field_validator("encryption_key")
    @classmethod
    def _valid_fernet_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value().encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("ENCRYPTION_KEY must be a urlsafe base64 Fernet key") from exc
        return value

    @property
    def enabled_module_keys(self) -> frozenset[str] | None:
        """Module keys allowed by ENABLED_MODULES, or None when every module is allowed ("*")."""
        raw = self.enabled_modules.strip()
        if raw in ("", "*"):
            return None
        return frozenset(part.strip() for part in raw.split(",") if part.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, read once from the environment."""
    return Settings()  # required fields come from the environment
