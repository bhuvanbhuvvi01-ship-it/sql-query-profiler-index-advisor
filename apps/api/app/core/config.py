from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, loaded from environment variables (and a .env file if present)."""

    model_config = SettingsConfigDict(env_file=("../../.env", ".env"), extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: PostgresDsn = Field(description="QueryLens' own database (users, analyses, slow logs)")
    redis_url: RedisDsn = Field(description="Rate limiting")
    jwt_secret: str = Field(min_length=32)
    # Fernet key used to encrypt stored connection strings: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = Field(min_length=44, max_length=44)
    cors_origins: str = "http://localhost:3000"
    # Optional: registered as the "Demo shop" connection by the seed script.
    demo_target_database_url: PostgresDsn | None = None
    statement_timeout_ms: int = Field(default=15_000, ge=100, le=300_000)
    whatif_timeout_ms: int = Field(default=60_000, ge=1_000, le=600_000)
    rate_limit_per_minute: int = Field(default=120, ge=1)
    analyze_rate_limit_per_minute: int = Field(default=30, ge=1)
    max_log_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg,unused-ignore]
