"""Environment-driven application configuration with OWASP API3 secret hygiene."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_contracts_dir() -> Path:
    """Resolve contracts/ directory in both Docker (/app/contracts) and bare-metal repo layouts."""
    candidates = [
        Path("/app/contracts"),
        Path(__file__).resolve().parents[3] / "contracts",
        Path.cwd().parent / "contracts",
        Path.cwd() / "contracts",
    ]
    for path in candidates:
        if path.is_dir():
            return path
    return candidates[1]


class Settings(BaseSettings):
    """Application settings sourced exclusively from environment variables (OWASP API3)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = Field(default="development")
    app_version: str = Field(default="1.0.0")
    log_level: str = Field(default="INFO")

    # PostgreSQL 16 + pgvector
    # Non-BYPASSRLS runtime connection (mgym_app)
    database_url: str = Field(
        default="postgresql://mgym_app:change-me-postgres-app@127.0.0.1:5433/music_gym"
    )
    # Privileged admin/migration connection (mgym_admin) — used ONLY for DDL/seed/maintenance
    database_admin_url: str = Field(
        default="postgresql://mgym_admin:change-me-postgres-admin@127.0.0.1:5433/music_gym"
    )

    # Authentication (local Stage 0 JWT or future OIDC)
    auth_mode: Literal["local", "oidc", "cognito"] = Field(default="local")
    jwt_secret: SecretStr = Field(default=SecretStr("change-me-in-prod"))
    app_secrets_key: SecretStr = Field(default=SecretStr(""))
    jwt_algorithm: str = Field(default="HS256")
    jwt_expires_seconds: int = Field(default=86400, ge=300, le=604800)

    # AI Execution Mode & Hybrid/Local Orchestration (ADR-16)
    ai_execution_mode: Literal["hybrid_gemini", "full_local"] = Field(default="hybrid_gemini")
    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    gemini_primary_model: str = Field(default="gemini-2.5-flash")
    gemini_fallback_model: str = Field(default="gemini-2.5-flash-lite")
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com/v1beta")
    gemini_timeout_seconds: float = Field(default=20.0, gt=0)

    # Local Ollama SLM (H7 Dynamic Model Manager)
    ollama_base_url: str = Field(default="http://host.docker.internal:11434")
    ollama_default_model: str = Field(default="qwen2.5:1.5b")
    ollama_timeout_seconds: float = Field(default=45.0, gt=0)
    host_ram_gb: float = Field(default=8.0, gt=0)

    # FinOps & Rate Limits (OWASP API4)
    monthly_ai_budget_usd: float = Field(default=10.0, ge=0.0)
    daily_ai_budget_usd: float = Field(default=1.0, ge=0.0)
    rate_limit_ai_rpm: int = Field(default=20, ge=1)
    rate_limit_api_rpm: int = Field(default=240, ge=1)

    # Network & Storage
    cors_origins: str = Field(default="http://localhost:8080,http://localhost:5173")
    blob_storage_dir: str = Field(default="/app/blobs")
    contracts_dir: Path = Field(default_factory=_default_contracts_dir)

    # Worker & Unified PaaS Single-Service Settings (all default OFF to preserve Stage 0 Compose)
    worker_poll_interval_s: float = Field(default=0.5, gt=0)
    worker_lease_seconds: int = Field(default=60, ge=10)
    inline_worker_fallback: bool = Field(default=False)
    auto_seed_on_boot: bool = Field(default=False)
    embedded_worker: bool = Field(default=False)
    serve_static_dir: str = Field(default="")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _clean_cors(cls, v: str) -> str:
        return v.strip() if isinstance(v, str) else "http://localhost:8080"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def gemini_api_key_configured(self) -> bool:
        val = self.gemini_api_key.get_secret_value().strip()
        return bool(val) and not val.startswith("change-me")

    def get_jwt_secret(self) -> str:
        return self.jwt_secret.get_secret_value()

    def get_app_secrets_key(self) -> str:
        return self.app_secrets_key.get_secret_value().strip()

    def get_gemini_api_key(self) -> str:
        return self.gemini_api_key.get_secret_value().strip()

    @property
    def async_database_url(self) -> str:
        return normalize_psycopg_url(self.database_url)

    @property
    def async_database_admin_url(self) -> str:
        return normalize_psycopg_url(self.database_admin_url)

    def redacted_dict(self) -> dict[str, object]:
        """Safe diagnostic snapshot with all secrets masked (OWASP API3)."""
        return {
            "app_env": self.app_env,
            "app_version": self.app_version,
            "auth_mode": self.auth_mode,
            "ai_execution_mode": self.ai_execution_mode,
            "gemini_api_key_configured": self.gemini_api_key_configured,
            "gemini_primary_model": self.gemini_primary_model,
            "gemini_fallback_model": self.gemini_fallback_model,
            "ollama_base_url": self.ollama_base_url,
            "ollama_default_model": self.ollama_default_model,
            "monthly_ai_budget_usd": self.monthly_ai_budget_usd,
            "daily_ai_budget_usd": self.daily_ai_budget_usd,
        }


def normalize_psycopg_url(url: str) -> str:
    """Convert standard postgres:// or postgresql:// URL to SQLAlchemy psycopg (v3) driver URL."""
    cleaned = (url or "").strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return cleaned
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    return cleaned


def normalize_raw_pg_dsn(url: str) -> str:
    """Convert postgres:// or postgresql+psycopg:// URL into a raw libpq/psycopg DSN."""
    cleaned = (url or "").strip()
    if cleaned.startswith("postgresql+psycopg://"):
        return "postgresql://" + cleaned[len("postgresql+psycopg://") :]
    if cleaned.startswith("postgres://"):
        return "postgresql://" + cleaned[len("postgres://") :]
    return cleaned


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
