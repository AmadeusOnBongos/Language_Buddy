from typing import Optional

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_token: str
    llm_provider: str = "groq"
    llm_model: str = "openai/gpt-oss-20b"
    llm_api_key: str
    llm_base_url: Optional[str] = "https://api.groq.com/openai/v1"
    german_level: str = "A1-A2"
    rag_top_k: int = 5
    rag_collection_name: str = "conversations"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    schedule_start_hour: int = Field(default=9, ge=0, le=23)
    schedule_end_hour: int = Field(default=22, ge=1, le=24)
    schedule_min_interval_minutes: int = Field(default=60, gt=0)
    schedule_max_interval_minutes: int = Field(default=240, gt=0)
    timezone: str = "Europe/Berlin"
    database_url: Optional[str] = None
    session_gap_minutes: int = Field(default=30, gt=0)
    data_dir: str = "."
    bot_mode: str = "polling"
    webhook_url: Optional[str] = None
    webhook_port: int = 8443
    reviewer_model: Optional[str] = None
    reviewer_temperature: float = 0.3
    converser_temperature: float = 0.7

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.schedule_start_hour >= self.schedule_end_hour:
            raise ValueError("SCHEDULE_START_HOUR must be before SCHEDULE_END_HOUR")
        if self.schedule_min_interval_minutes > self.schedule_max_interval_minutes:
            raise ValueError("SCHEDULE_MIN_INTERVAL_MINUTES must not exceed the maximum")
        return self


settings = Settings()
