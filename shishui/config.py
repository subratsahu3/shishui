"""Configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass
class Settings:
    agent_name: str = "Shishui"
    base_dir: Path = BASE_DIR
    data_dir: Path = field(default_factory=lambda: BASE_DIR / "data")
    reports_dir: Path = field(default_factory=lambda: BASE_DIR / "reports")
    static_dir: Path = field(default_factory=lambda: BASE_DIR / "static")
    jobs_db_path: Path = field(default_factory=lambda: BASE_DIR / "data" / "shishui_jobs.db")

    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", "").strip())
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip())
    default_db_url: str = field(default_factory=lambda: os.getenv("DEFAULT_DB_URL", "").strip())
    google_service_account_json: str = field(
        default_factory=lambda: os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    )

    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", "").strip())
    smtp_port: int = field(default_factory=lambda: int(os.getenv("SMTP_PORT", "587")))
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", "").strip())
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", "").strip())
    report_recipient_email: str = field(
        default_factory=lambda: os.getenv("REPORT_RECIPIENT_EMAIL", "").strip()
    )
    report_webhook_url: str = field(default_factory=lambda: os.getenv("REPORT_WEBHOOK_URL", "").strip())

    allow_private_urls: bool = field(
        default_factory=lambda: os.getenv("ALLOW_PRIVATE_URLS", "false").lower() in {"1", "true", "yes"}
    )
    host: str = field(default_factory=lambda: os.getenv("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.getenv("PORT", "8000")))

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    @property
    def has_openai_key(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key != "your_openai_api_key_here")


settings = Settings()
settings.ensure_dirs()
