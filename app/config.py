import re
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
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
    bot_mode: Literal["polling", "webhook"] = "polling"
    webhook_url: Optional[str] = None
    webhook_port: int = Field(default=8443, ge=1, le=65535)
    webhook_secret: Optional[str] = None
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

    @model_validator(mode="after")
    def validate_webhook(self):
        if self.bot_mode == "webhook":
            url = urlsplit(self.webhook_url or "")
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.path not in ("", "/")
                or url.query
                or url.fragment
            ):
                raise ValueError("WEBHOOK_URL must be a public HTTPS base URL")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", self.webhook_secret or ""):
                raise ValueError("WEBHOOK_SECRET must be 1–256 letters, digits, underscores or hyphens")
        return self


settings = Settings()
