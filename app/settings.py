"""Settings read from environment variables (and a local .env file, if present)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_path: str = "data/copperline.db"
    app_url: str = "http://localhost:8000"
    session_secret: str = ""
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openai/gpt-oss-120b"
    openrouter_provider: str = "cerebras"
    openrouter_reasoning_effort: str = "low"
    openrouter_max_tokens: int = 1500
    openrouter_timeout: float = 30
    demo_mode: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
