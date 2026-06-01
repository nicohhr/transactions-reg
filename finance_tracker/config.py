from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path


def _env(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value is None:
            continue
        value = value.strip()
        if value:
            return value
    return None


@dataclass(frozen=True)
class Settings:
    sheet_id: str | None
    gmail_label: str
    gmail_label_id: str | None
    hermes_telegram_channel: str
    pubsub_topic: str | None
    webhook_secret: str | None
    state_path: Path
    queue_path: Path
    notification_queue_path: Path
    spreadsheet_url: str | None
    max_messages_per_iteration: int = 20
    parse_failure_queue_path: Path = field(default_factory=lambda: Path("./data/parse_failures.jsonl"))
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        sheet_id = _env("FINANCE_SHEET_ID")
        return cls(
            sheet_id=sheet_id,
            gmail_label=os.getenv("FINANCE_GMAIL_LABEL", "transactions"),
            gmail_label_id=_env("FINANCE_GMAIL_LABEL_ID"),
            hermes_telegram_channel=_env("HERMES_TELEGRAM_CHANNEL", "FINANCE_HERMES_TELEGRAM_CHANNEL") or "Transactions",
            pubsub_topic=_env("FINANCE_PUBSUB_TOPIC"),
            webhook_secret=_env("FINANCE_WEBHOOK_SECRET"),
            state_path=Path(os.getenv("FINANCE_STATE_PATH", "./data/state.json")),
            queue_path=Path(os.getenv("FINANCE_QUEUE_PATH", "./data/queue.jsonl")),
            notification_queue_path=Path(os.getenv("FINANCE_NOTIFICATION_QUEUE_PATH", "./data/telegram_notifications.jsonl")),
            spreadsheet_url=_env("FINANCE_SPREADSHEET_URL") or spreadsheet_url_for_id(sheet_id),
            max_messages_per_iteration=_int_env("FINANCE_MAX_MESSAGES_PER_ITERATION", 20),
            parse_failure_queue_path=Path(os.getenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", "./data/parse_failures.jsonl")),
            telegram_bot_token=_env("TELEGRAM_BOT_TOKEN", "FINANCE_TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_env("TELEGRAM_CHAT_ID", "FINANCE_TELEGRAM_CHAT_ID"),
        )


def spreadsheet_url_for_id(sheet_id: str | None) -> str | None:
    if not sheet_id:
        return None
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default
