from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(encoding="utf-8-sig")


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _parse_email_list(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    normalized = value.replace(";", ",")
    return tuple(item.strip() for item in normalized.split(",") if item.strip())

@dataclass(frozen=True)
class Settings:
    database_url: str
    default_seed_days: int
    warn_threshold: float
    timezone: str
    auto_sync_interval_hours: int
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from_email: str
    alert_email_recipients: tuple[str, ...]
    smtp_use_tls: bool
    smtp_use_ssl: bool


def load_settings() -> Settings:
    database_url = (
        os.getenv("MYSQL_URL")
        or os.getenv("DATABASE_URL")
        or "sqlite:///subscription_dashboard.db"
    )
    default_seed_days = int(os.getenv("DEFAULT_SEED_DAYS", "45"))
    warn_threshold = float(os.getenv("WARN_THRESHOLD", "0.85"))
    timezone = os.getenv("TIMEZONE", "Asia/Shanghai")
    auto_sync_interval_hours = int(os.getenv("AUTO_SYNC_INTERVAL_HOURS", "3"))
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_username = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_from_email = os.getenv("SMTP_FROM_EMAIL", "").strip()
    alert_email_recipients = _parse_email_list(os.getenv("ALERT_EMAIL_TO"))
    smtp_use_tls = _parse_bool(os.getenv("SMTP_USE_TLS"), default=True)
    smtp_use_ssl = _parse_bool(os.getenv("SMTP_USE_SSL"), default=False)
    return Settings(
        database_url=database_url,
        default_seed_days=default_seed_days,
        warn_threshold=warn_threshold,
        timezone=timezone,
        auto_sync_interval_hours=auto_sync_interval_hours,
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_username=smtp_username,
        smtp_password=smtp_password,
        smtp_from_email=smtp_from_email,
        alert_email_recipients=alert_email_recipients,
        smtp_use_tls=smtp_use_tls,
        smtp_use_ssl=smtp_use_ssl,
    )


SETTINGS = load_settings()
