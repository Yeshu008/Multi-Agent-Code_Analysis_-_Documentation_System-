# backend/app/config.py
from pydantic_settings import BaseSettings
from pydantic import AnyUrl, Field



class Settings(BaseSettings):
    APP_NAME: str = "MultiAgent DocSys - Milestone1"
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/database.db"
    SECRET_KEY: str = "change-me-to-a-secure-random-string"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    UPLOAD_DIR: str = "./data/uploads"
    MAX_UPLOAD_MB: int = 100
    GITHUB_ARCHIVE_TIMEOUT: int = 30  # seconds
    CORS_ALLOW_ORIGINS: list[str] = Field(default_factory=lambda: ["http://localhost:8501", "http://localhost:8000"])

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
