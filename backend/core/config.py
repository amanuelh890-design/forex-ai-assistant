from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    min_trade_confidence: float = 70.0
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application Metadata
    app_name: str = "Forex AI Assistant"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = True
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Hard Safety Guardrail: System is strictly analysis-only
    enable_auto_trading: bool = Field(default=False)

    # Backend API Server
    backend_host: str = "127.0.0.1"
    backend_port: int = Field(default=8000, ge=1024, le=65535)

    # Neon PostgreSQL
    database_url: SecretStr = Field(
        default=SecretStr(
            "postgresql+psycopg://user:password@localhost:5432/forex_assistant"
        )
    )

    # Google Gemini API
    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    gemini_model: str = Field(default="gemini-3.8-flash")

    # Security & Webhooks
    webhook_secret: SecretStr = Field(default=SecretStr(""))

    # Myfxbook Official API (Optional until configured)
    myfxbook_base_url: str = Field(default="https://www.myfxbook.com/api")
    myfxbook_email: SecretStr = Field(default=SecretStr(""))
    myfxbook_password: SecretStr = Field(default=SecretStr(""))

    # Authorized Economic Calendar Provider
    economic_calendar_provider: str = Field(default="finnhub")
    economic_calendar_api_url: str = Field(
        default="https://finnhub.io/api/v1/calendar/economic"
    )
    economic_calendar_api_key: SecretStr = Field(default=SecretStr(""))

    @field_validator("enable_auto_trading")
    @classmethod
    def forbid_auto_trading(cls, value: bool) -> bool:
        if value is True:
            raise ValueError(
                "SECURITY VIOLATION: Automatic trade execution is permanently disabled in this application."
            )
        return False

    @field_validator("database_url")
    @classmethod
    def normalize_postgres_scheme(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if raw.startswith("postgres://"):
            raw = "postgresql+psycopg://" + raw[len("postgres://") :]
        elif raw.startswith("postgresql://"):
            raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
        return SecretStr(raw)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()