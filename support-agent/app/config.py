import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    app_db_path: str = "data/support.db"
    checkpoint_db_path: str = "data/checkpoints.db"
    store_policy_path: str = "data/store_policy.md"
    langgraph_strict_msgpack: bool = True


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    os.environ.setdefault("APP_DB_PATH", settings.app_db_path)
    if settings.langgraph_strict_msgpack:
        os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
    return settings


def load_store_policy(policy_path: str | Path | None = None) -> str:
    path = Path(policy_path or get_settings().store_policy_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Store policy file not found at {path}. Create data/store_policy.md first."
        )
    return path.read_text(encoding="utf-8").strip()