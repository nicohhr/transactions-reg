from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    sheet_id: str | None
    gmail_label: str
    gmail_label_id: str | None
    pubsub_topic: str | None
    webhook_secret: str | None
    state_path: Path
    queue_path: Path
    notification_queue_path: Path
    spreadsheet_url: str | None
    parse_failure_queue_path: Path = field(default_factory=lambda: Path("./data/parse_failures.jsonl"))

    @classmethod
    def from_env(cls) -> "Settings":
        sheet_id = os.getenv("FINANCE_SHEET_ID")
        return cls(
            sheet_id=sheet_id,
            gmail_label=os.getenv("FINANCE_GMAIL_LABEL", "transactions"),
            gmail_label_id=os.getenv("FINANCE_GMAIL_LABEL_ID"),
            pubsub_topic=os.getenv("FINANCE_PUBSUB_TOPIC"),
            webhook_secret=os.getenv("FINANCE_WEBHOOK_SECRET"),
            state_path=Path(os.getenv("FINANCE_STATE_PATH", "./data/state.json")),
            queue_path=Path(os.getenv("FINANCE_QUEUE_PATH", "./data/queue.jsonl")),
            notification_queue_path=Path(os.getenv("FINANCE_NOTIFICATION_QUEUE_PATH", "./data/telegram_notifications.jsonl")),
            spreadsheet_url=os.getenv("FINANCE_SPREADSHEET_URL") or spreadsheet_url_for_id(sheet_id),
            parse_failure_queue_path=Path(os.getenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", "./data/parse_failures.jsonl")),
        )


def spreadsheet_url_for_id(sheet_id: str | None) -> str | None:
    if not sheet_id:
        return None
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"
