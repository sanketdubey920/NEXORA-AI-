"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings with safe defaults for local development."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "NEXORA AI"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    # Security & Auth
    jwt_secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-in-production-64-bytes-min",
        min_length=32,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # Database & Vector Store
    database_url: str = (
        "postgresql+psycopg://career_agent:career_agent_dev_password@localhost:5433/career_agent"
    )

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # S3-Compatible Object Storage
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_bucket_name: str = "career-agent-private"
    s3_region: str = "us-east-1"

    # Security & Rate Limiting
    rate_limit_fail_open: bool = True
    enforce_csrf: bool = True

    # LLM Provider (Provider-agnostic via LangChain)
    llm_provider: Literal["google_genai", "openai", "anthropic"] = "google_genai"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    llm_fast_model: str = "gemini-3.5-flash-lite"
    llm_reasoning_model: str = "gemini-3.5-flash"
    embedding_model: str = "models/gemini-embedding-001"
    llm_max_retries: int = 2
    llm_timeout_seconds: float = 45.0

    # Web Search
    search_provider: Literal["tavily", "gemini_grounding"] = "tavily"
    tavily_api_key: str = ""

    # Upload & Safety Limits
    max_upload_size_bytes: int = 10 * 1024 * 1024  # 10 MB
    max_pdf_pages: int = 20

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_production_secret(cls, value: str, info) -> str:
        env = info.data.get("environment", "development")
        if env == "production" and "dev-only" in value:
            raise ValueError("JWT_SECRET_KEY must be overridden in production.")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
