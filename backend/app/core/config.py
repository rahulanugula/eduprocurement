from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "EduProcure"
    ENVIRONMENT: str = "development"
    SECRET_KEY: str = "eduprocure-dev-secret-key-change-in-production-2026"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
    MONGO_URI: str = "mongodb://localhost:27017"
    MONGO_DB_NAME: str = "eduprocure"
    DB_MODE: str = "sql"  # 'sql', 'mongo', or 'local'
    DATABASE_URL: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'eduprocure.sqlite3').as_posix()}"
    SQL_ECHO: bool = False
    MONGO_TIMEOUT_MS: int = 10000
    MONGO_TLS_INSECURE: bool = False
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    UPLOAD_DIR: str = str(BASE_DIR / "uploads")
    DATA_DIR: str = str(BASE_DIR / "data" / "db")
    PHASE1_PR_DISABLED: bool = True
    SCHOOL_TIMEZONE: str = "Asia/Kolkata"
    MAX_REQUIRED_BY_DAYS: int = 730
    MAX_REQUIREMENT_LINES: int = 50

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    class Config:
        env_file = str(BASE_DIR / ".env")
        extra = "ignore"


settings = Settings()
Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
Path(settings.DATA_DIR).mkdir(parents=True, exist_ok=True)
