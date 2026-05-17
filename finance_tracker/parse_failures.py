from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finance_tracker.config import Settings
from finance_tracker.models import EmailMessage
from finance_tracker.state import JsonlQueue


def parse_failure_event(message: EmailMessage, parse_error: Exception, settings: Settings) -> dict[str, Any]:
    return {
        "event_type": "parse_failure",
        "emitted_at": datetime.now(timezone.utc).isoformat(),
        "gmail_message_id": message.gmail_message_id,
        "gmail_thread_id": message.gmail_thread_id,
        "gmail_history_id": message.gmail_history_id,
        "received_at": message.received_at.isoformat() if message.received_at else None,
        "sender": message.sender,
        "subject": message.subject,
        "body": message.body,
        "snippet": message.snippet,
        "label_ids": list(message.label_ids),
        "parse_error": str(parse_error),
        "parse_error_type": type(parse_error).__name__,
        "context": {
            "sheet_id": settings.sheet_id,
            "spreadsheet_url": settings.spreadsheet_url,
            "gmail_label": settings.gmail_label,
            "gmail_label_id": settings.gmail_label_id,
            "state_path": str(settings.state_path),
            "queue_path": str(settings.queue_path),
            "notification_queue_path": str(settings.notification_queue_path),
            "parse_failure_queue_path": str(settings.parse_failure_queue_path),
            "pubsub_topic": settings.pubsub_topic,
        },
    }


def enqueue_parse_failure(path: Path, message: EmailMessage, parse_error: Exception, settings: Settings) -> None:
    JsonlQueue(path).enqueue(parse_failure_event(message, parse_error, settings))
