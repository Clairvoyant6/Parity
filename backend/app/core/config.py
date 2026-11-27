from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_ROOT / ".env", extra="ignore")

    DATABASE_URL: str = ""
    PARITY_DATA_DIR: Path = BACKEND_ROOT / ".parity"
    PARITY_MAX_UPLOAD_BYTES: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    PARITY_SOURCE_HOURS: int = Field(default=24, ge=0, le=168)
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = ""
    PARITY_ENABLE_GROQ: bool = False
    PARITY_ENABLE_SHAP: bool = False


settings = Settings()
