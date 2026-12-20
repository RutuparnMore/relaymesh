"""Environment-driven application settings."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = Field(default="dev")
    dev_fallbacks_enabled: bool = Field(default=True)
    log_level: str = Field(default="INFO")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,https://localhost"
    )

    # Strictly isolated signing keys for the two planes
    user_jwt_secret: str = Field(default="dev-only-user-plane-secret-change-in-production-01")
    observer_jwt_secret: str = Field(default="dev-only-observer-plane-secret-change-in-production-02")
    observer_mfa_encryption_key: str = Field(default="")
    user_mfa_encryption_key: str = Field(default="")
    local_file_signing_secret: str = Field(default="dev-only-file-signing-secret-change-in-production-03")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=15, ge=5, le=120)
    user_mfa_challenge_minutes: int = Field(default=5, ge=1, le=15)
    user_cookie_name: str = Field(default="relaymesh_user_session")
    user_cookie_secure: bool = Field(default=False)
    user_max_failed_attempts: int = Field(default=5, ge=3, le=20)
    user_lockout_seconds: int = Field(default=900, ge=60, le=86400)
    observer_jwt_expire_minutes: int = Field(default=15, ge=5, le=120)
    observer_mfa_challenge_minutes: int = Field(default=5, ge=1, le=15)
    observer_cookie_name: str = Field(default="relaymesh_observer_session")
    observer_cookie_secure: bool = Field(default=False)
    observer_max_failed_attempts: int = Field(default=5, ge=3, le=20)
    observer_lockout_seconds: int = Field(default=900, ge=60, le=86400)

    # MongoDB
    mongodb_uri: str = Field(default="mongodb://localhost:27017/?replicaSet=rs0")
    mongodb_db_name: str = Field(default="cross_team_observer")
    mongodb_connect_timeout_ms: int = Field(default=2500, ge=500)

    # Redis Pub/Sub
    redis_url: str = Field(default="redis://localhost:6379/0")

    # S3 / MinIO
    s3_endpoint_url: str = Field(default="")
    s3_public_endpoint_url: str = Field(default="")
    s3_access_key: str = Field(default="")
    s3_secret_key: str = Field(default="")
    s3_bucket: str = Field(default="proof-artifacts")
    s3_region: str = Field(default="us-east-1")
    s3_presign_expire_seconds: int = Field(default=900, ge=60, le=86400)
    local_storage_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[1] / "data" / "proof_artifacts"
    )
    max_upload_size_mb: int = Field(default=15, ge=1, le=100)

    # Secret invite codes enabling signup (blank disables self-signup in prod; ephemeral in dev memory mode)
    admin_signup_code: str = Field(default="")
    employee_signup_code: str = Field(default="")

    # Optional email domain restriction for self-signup (comma-separated, blank allows all)
    allowed_signup_email_domains: str = Field(default="")

    # Optional automatic seeding on startup in dev fallback mode
    auto_seed_memory_mode: bool = Field(default=True)
    seed_admin_email: str = Field(default="admin@acme.internal")
    seed_admin_password: str = Field(default="")
    seed_user_password: str = Field(default="")
    seed_observer_name: str = Field(default="observer@acme.internal")
    seed_observer_password: str = Field(default="")

    @field_validator("cors_origins")
    @classmethod
    def _clean_cors(cls, v: str) -> str:
        return v.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        # Exact-match managed-host HTTPS origin when deployed on Render or Railway.
        render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if render_url.startswith("https://") and render_url not in origins:
            origins.append(render_url)
        railway_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip().strip("/")
        if railway_domain:
            railway_url = f"https://{railway_domain}"
            if railway_url not in origins:
                origins.append(railway_url)
        return origins

    static_frontend_dir: Path | None = Field(default=None)

    @property
    def allowed_signup_domain_list(self) -> list[str]:
        return [
            d.strip().lower().lstrip("@")
            for d in self.allowed_signup_email_domains.split(",")
            if d.strip()
        ]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def is_prod(self) -> bool:
        return self.app_env.lower() in {"prod", "production"}

    def validate_production_secrets(self) -> None:
        if not self.is_prod:
            return
        if self.dev_fallbacks_enabled:
            raise ValueError("DEV_FALLBACKS_ENABLED must be false in production.")
        if self.user_jwt_secret == self.observer_jwt_secret:
            raise ValueError("USER_JWT_SECRET and OBSERVER_JWT_SECRET must be distinct.")
        if not self.observer_mfa_encryption_key or len(self.observer_mfa_encryption_key) < 32:
            raise ValueError("OBSERVER_MFA_ENCRYPTION_KEY must be set (>=32 chars) in production.")
        if not self.user_mfa_encryption_key or len(self.user_mfa_encryption_key) < 32:
            raise ValueError("USER_MFA_ENCRYPTION_KEY must be set (>=32 chars) in production.")
        if not self.observer_cookie_secure:
            raise ValueError("OBSERVER_COOKIE_SECURE must be true in production (HTTPS/TLS 1.3).")
        if not self.user_cookie_secure:
            raise ValueError("USER_COOKIE_SECURE must be true in production (HTTPS/TLS 1.3).")
        for name, val in [
            ("USER_JWT_SECRET", self.user_jwt_secret),
            ("OBSERVER_JWT_SECRET", self.observer_jwt_secret),
            ("LOCAL_FILE_SIGNING_SECRET", self.local_file_signing_secret),
        ]:
            if len(val) < 32 or "dev-only" in val or "change-me" in val:
                raise ValueError(f"{name} must be a strong secret (>=32 chars) in production.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
