from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "IT Asset Management API"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./it_assets.db"

    JWT_SECRET_KEY: str = "dev-secret-change-in-production-at-least-32-chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    DEFAULT_USER_PASSWORD: str = "User@123456"

    LOGIN_RATE_LIMIT_PER_MINUTE: int = 5
    LOGIN_LOCKOUT_THRESHOLD: int = 5
    LOGIN_LOCKOUT_BASE_SECONDS: int = 60

    CORS_ORIGINS: str = "http://localhost:3000"

    STORAGE_LOCAL_DIR: str = "./storage"
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB

    WARRANTY_ALERT_DAYS: str = "90,30,7"
    WARRANTY_JOB_HOUR_UTC: int = 1
    WARRANTY_JOB_MINUTE_UTC: int = 0
    HANDOVER_PENDING_ALERT_DAYS: int = 3

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def warranty_alert_days_list(self) -> list[int]:
        return sorted(
            {int(day.strip()) for day in self.WARRANTY_ALERT_DAYS.split(",") if day.strip()},
            reverse=True,
        )

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_db_url(cls, v: str) -> str:
        if not v:
            raise ValueError("DATABASE_URL must not be empty")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
