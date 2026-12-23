from __future__ import annotations

import re
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    anthropic_api_key: str = ""
    claude_model: str = "claude-haiku-5-5"
    openrouter_api_key: str = ""
    openrouter_model: str = "deepseek/deepseek-v4.1-flash-1017"
    llm_provider: str = "anthropic"
    llm_max_tokens: int = 4000
    llm_timeout_s: float = 120.0
    llm_input_usd_per_mtok: float = 0.0
    llm_output_usd_per_mtok: float = 0.0

    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""
    youtube_privacy: str = "private"

    instagram_graph_version: str = "v26.0"
    instagram_app_id: str = ""
    instagram_access_token: str = ""
    instagram_app_secret: str = ""

    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_approver_chat_ids: str = ""

    drive_service_account_file: str = ""
    drive_final_folder_id: str = ""
    drive_done_folder_id: str = ""
    drive_music_folder_id: str = ""
    drive_failed_folder_id: str = ""
    drive_pre_edited: bool = True

    @field_validator("drive_final_folder_id", "drive_done_folder_id", "drive_music_folder_id",
                     "drive_failed_folder_id")
    @classmethod
    def _folder_id(cls, value: str) -> str:
        match = re.search(r"(?:/folders/|[?&]id=)([A-Za-z0-9_-]+)", value)
        return match.group(1) if match else value.strip()
    drive_refresh_token: str = ""

    token_encryption_key: str = ""
    status_token: str = ""
    dashboard_password: str = ""
    session_secret: str = ""
    web_port: int = 8000
    catalog_api_url: str = ""
    sales_api_user: str = ""
    sales_api_password: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""
    dashboard_url: str = ""
    media_retention_days: int = 30

    database_url: str = "postgresql+psycopg2://localhost:5432/affiliate"
    redis_url: str = "redis://localhost:6379/1"

    timezone: str = "Asia/Jakarta"
    temp_dir: str = "/tmp/affiliate"
    media_dir: str = "media"
    dry_run: bool = True
    auto_publish: bool = False
    log_level: str = "INFO"

    products_csv_path: str = "data/products.csv"

    whisper_model: str = "small"
    whisper_compute_type: str = "int8"

    @property
    def assets_dir(self) -> Path:
        return BASE_DIR / "assets"

    @property
    def font_path(self) -> Path:
        return self.assets_dir / "fonts" / "Roboto-Bold.ttf"


settings = Settings()
