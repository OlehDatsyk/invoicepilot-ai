"""Application settings, loaded from environment variables (and an optional .env file).

Nothing here is a secret by default: every key, password and token comes from the environment.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-0123456789"  # noqa: S105 - rejected in production

ExtractionProviderName = Literal["auto", "none", "pdf_text", "openai", "anthropic", "gemini"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "InvoicePilot AI"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    run_migrations_on_start: bool = False

    # Database
    database_url: str = "postgresql+psycopg://invoicepilot:invoicepilot@127.0.0.1:5462/invoicepilot"
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # Auth
    jwt_secret_key: str = DEV_JWT_SECRET
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    password_reset_minutes: int = 30
    registration_enabled: bool = True
    cookie_secure: bool | None = None

    # URLs / CORS
    frontend_url: str = "http://localhost:5173"
    backend_url: str = "http://localhost:8000"
    cors_origins: str = ""
    frontend_dist: str | None = None
    render_external_url: str | None = None

    # Document storage. "database" keeps files in PostgreSQL (durable on hosts with ephemeral disks),
    # "local" writes to LOCAL_STORAGE_DIR (use a persistent volume), "s3" uses a private S3-compatible bucket.
    storage_backend: Literal["database", "local", "s3"] = "database"
    local_storage_dir: str = "./data/documents"
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_prefix: str = "invoicepilot/"

    # Upload validation
    max_upload_mb: int = 10
    max_pdf_pages: int = 50
    max_image_pixels: int = 40_000_000
    reject_active_pdf_content: bool = True

    # Malware scanning integration point ("clamav" talks to clamd over TCP)
    malware_scanner: Literal["none", "clamav"] = "none"
    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3310
    clamav_timeout_seconds: float = 30.0
    malware_scan_fail_closed: bool = True

    # Extraction (OCR / AI). "auto" uses the first AI provider with a key, else the local PDF text reader.
    extraction_provider: ExtractionProviderName = "auto"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-5"
    anthropic_refusal_fallback: bool = True
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    provider_timeout_seconds: float = 90.0
    provider_max_retries: int = 2
    ai_max_output_tokens: int = 8000
    ai_max_pages: int = 10
    ai_daily_extractions_per_workspace: int = 50
    low_confidence_threshold: float = 0.8

    # Background extraction worker (runs inside the web process by default)
    embedded_worker: bool = True
    worker_poll_seconds: float = 2.0
    extraction_max_attempts: int = 3
    # Wait before retrying a retryable failure (rate limit, timeout, 5xx), multiplied by the attempt number.
    extraction_retry_seconds: int = 60
    extraction_stale_minutes: int = 15

    # Email (password reset)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True

    rate_limit_enabled: bool = True

    @field_validator("database_url")
    @classmethod
    def _normalise_db_url(cls, value: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @model_validator(mode="after")
    def _render_defaults(self) -> Settings:
        if self.render_external_url:
            url = self.render_external_url.rstrip("/")
            if "frontend_url" not in self.model_fields_set:
                self.frontend_url = url
            if "backend_url" not in self.model_fields_set:
                self.backend_url = url
        return self

    @model_validator(mode="after")
    def _checks(self) -> Settings:
        if self.app_env == "production":
            if self.jwt_secret_key == DEV_JWT_SECRET or len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be set to a random value of at least 32 characters")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("STORAGE_BACKEND=s3 requires S3_BUCKET")
        if not 0 < self.low_confidence_threshold <= 1:
            raise ValueError("LOW_CONFIDENCE_THRESHOLD must be between 0 and 1")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production or self.backend_url.startswith("https://")

    @property
    def allowed_origins(self) -> list[str]:
        origins = {self.frontend_url.rstrip("/")}
        origins.update(o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip())
        return sorted(o for o in origins if o)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
