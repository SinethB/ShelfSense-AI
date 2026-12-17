"""Application settings, loaded from environment variables (12-factor).

Secrets are never hard-coded: every sensitive value comes from the environment and
production start-up refuses insecure combinations (see ``validate_for_environment``).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ShelfSense AI"
    app_env: Literal["local", "test", "staging", "production"] = "local"
    log_level: str = "INFO"
    log_json: bool = False

    # Owner connection: used by Alembic migrations and administrative scripts.
    database_url: str = "postgresql+psycopg://shelfsense:shelfsense@localhost:5432/shelfsense"
    # Runtime connection: a non-owner role WITHOUT BYPASSRLS so Row Level Security applies.
    database_app_url: str | None = None
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # Authentication. "supabase" verifies Supabase Auth JWTs; "local" enables a dev-only login.
    auth_mode: Literal["supabase", "local"] = "local"
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_jwt_secret: str | None = None  # legacy HS256 projects; JWKS is used otherwise
    jwt_audience: str = "authenticated"
    local_jwt_secret: str = Field(default="dev-only-insecure-secret-change-me-please-32b", min_length=32)
    local_token_ttl_minutes: int = 60 * 8

    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:8081"]

    # Uploads
    max_upload_mb: int = 15
    max_import_rows: int = 250_000

    # Rate limiting for expensive endpoints (requests per window per user).
    rate_limit_ml_per_hour: int = 6
    rate_limit_assistant_per_minute: int = 20

    # Optional LLM (any OpenAI-compatible chat-completions endpoint). When unset, the
    # assistant answers with deterministic, template-based explanations.
    llm_api_base: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = 20.0

    # ML
    model_artifact_dir: str = "../ml/artifacts"
    forecast_horizon_days: int = 30
    service_level: float = 0.95

    @property
    def runtime_database_url(self) -> str:
        return self.database_app_url or self.database_url

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_base and self.llm_model)

    @model_validator(mode="after")
    def validate_for_environment(self) -> Settings:
        if self.app_env == "production":
            if self.auth_mode != "supabase":
                raise ValueError("AUTH_MODE=local is not allowed in production")
            if not self.supabase_url:
                raise ValueError("SUPABASE_URL is required in production")
            if not self.database_app_url:
                raise ValueError("DATABASE_APP_URL (non-owner role) is required in production")
            if any(o == "*" for o in self.cors_origins):
                raise ValueError("Wildcard CORS origins are not allowed in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
