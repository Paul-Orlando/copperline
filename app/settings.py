"""Settings read from environment variables (and a local .env file, if present)."""

from functools import lru_cache

from pydantic import Field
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
    # The simulator is shared by every visitor, so its speed is a server setting: 1 is real
    # time, 5 moves prices five times as fast (and brings market events five times as often).
    sim_speed: float = Field(default=1.0, ge=0.1, le=50)
    # Minutes between random market events at speed 1; 0 turns them off.
    event_interval_minutes: float = Field(default=3.0, ge=0)
    # The owner's Operations view: off (404) unless a passcode is set.
    ops_passcode: str = ""
    # Monthly AI budget in US dollars, for the Operations view's cost check.
    openrouter_monthly_cap: float = Field(default=5.0, ge=0)
    # Seconds before the (simulated) support team answers a new case.
    support_reply_seconds: float = Field(default=20.0, ge=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
