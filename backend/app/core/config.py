from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_version: str = "0.1.0"
    backend_port: int = 8000

    database_url: str = "postgresql+psycopg://afyacity:change_me_local_dev@postgres:5432/afyacity"
    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    secret_key: str = "change_me_generate_with_openssl_rand_hex_32"
    access_token_expire_minutes: int = Field(default=480, ge=1)
    mfa_challenge_expire_minutes: int = Field(default=10, ge=1)
    totp_issuer: str = "AfyaCity AI"
    auth_rate_limit_max_attempts: int = Field(default=5, ge=1)
    auth_rate_limit_window_seconds: int = Field(default=900, ge=1)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    pii_hash_salt: str = "change_me_never_store_in_db"
    file_encryption_key: str = "change_me_generate_fernet_key"
    upload_storage_dir: str = "/app/storage"
    max_upload_bytes: int = Field(default=26_214_400, ge=1)
    upload_chunk_size_bytes: int = Field(default=1_048_576, ge=1)
    raw_file_retention_days: int = 30

    ocr_engine: str = "tesseract"
    ocr_languages: str = "eng+swa"
    ocr_pdf_dpi: int = Field(default=200, ge=72, le=600)
    ocr_max_pdf_pages: int = Field(default=25, ge=1, le=200)
    ocr_max_image_pixels: int = Field(default=25_000_000, ge=100_000)

    llm_provider: str = "mock"
    llm_model: str = "gpt-6"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    llm_timeout_seconds: float = 60.0

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
