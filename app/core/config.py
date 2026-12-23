"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_logger = logging.getLogger(__name__)

AppEnv = Literal["development", "staging", "production", "test"]


class Settings(BaseSettings):
    """Typed application settings validated via Pydantic v2."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    APP_ENV: AppEnv = "development"
    APP_NAME: str = "Iona API"
    API_BASE_URL: str = "http://localhost:8000"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = ""
    TEST_DATABASE_URL: str = ""

    # Redis
    REDIS_URL: str = "redis://127.0.0.1:6379/0"

    # Auth & Security
    JWT_SECRET: str = ""
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TTL_MINUTES: int = 15
    REFRESH_TTL_DAYS: int = 30
    COOKIE_DOMAIN: str = ""
    COOKIE_SECURE: bool = False

    # Frontend origins
    STORE_URL: str = "http://localhost:4050"
    ADMIN_URL: str = "http://localhost:4051"
    DASHBOARD_URL: str = "http://localhost:4052"
    EXTRA_CORS_ORIGINS: str = ""

    # Storage (Cloudinary)
    STORAGE_DRIVER: str = "cloudinary"
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""

    # Email (Resend)
    EMAIL_PROVIDER: str = "resend"
    EMAIL_FROM: str = ""
    RESEND_API_KEY: str = ""
    SUPPORT_ALERT_EMAIL: str = ""

    # AI / LLM (Gemini)
    GEMINI_API_KEY: str = ""
    GEMINI_CHAT_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-2"

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/google/callback"

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = True

    @field_validator("APP_ENV", mode="before")
    @classmethod
    def _normalize_app_env(cls, value: object) -> str:
        raw = str(value or "development").strip().lower()
        aliases = {
            "dev": "development",
            "local": "development",
            "prod": "production",
            "testing": "test",
        }
        return aliases.get(raw, raw)

    @field_validator("COOKIE_DOMAIN", mode="before")
    @classmethod
    def _normalize_cookie_domain(cls, value: object) -> str:
        return str(value or "").strip()

    @model_validator(mode="after")
    def _validate_security_defaults(self) -> Settings:
        secret = self.JWT_SECRET.strip()
        is_placeholder = secret.upper().startswith("CHANGE_ME")
        if self.APP_ENV == "production":
            if not secret or is_placeholder or len(secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a random string of at least 32 characters "
                    "in production."
                )
        elif not secret or is_placeholder:
            self.JWT_SECRET = secrets.token_urlsafe(48)
            _logger.warning(
                "JWT_SECRET is unset or placeholder; using ephemeral secret for %s.",
                self.APP_ENV,
            )
        return self

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def is_development(self) -> bool:
        return self.APP_ENV == "development"

    @property
    def is_testing(self) -> bool:
        return self.APP_ENV == "test"

    @property
    def cookie_domain_or_none(self) -> str | None:
        return self.COOKIE_DOMAIN or None

    @property
    def async_database_url(self) -> str:
        url = self.DATABASE_URL.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def allowed_origins(self) -> list[str]:
        raw_items = [self.STORE_URL, self.ADMIN_URL, self.DASHBOARD_URL]
        if self.EXTRA_CORS_ORIGINS:
            raw_items.extend(self.EXTRA_CORS_ORIGINS.split(","))
        seen: set[str] = set()
        origins: list[str] = []
        for item in raw_items:
            cleaned = item.strip().rstrip("/")
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                origins.append(cleaned)
        return origins


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


settings = get_settings()
