from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from finance_tracker.config import Settings
from finance_tracker.models import EmailMessage
from finance_tracker.state import JsonlQueue


def parse_failure_event(message: EmailMessage, parse_error: Exception, settings: Settings) -> dict[str, Any]:
    event = {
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
    event["event_id"] = parse_failure_event_id(event)
    return event


def enqueue_parse_failure(path: Path, message: EmailMessage, parse_error: Exception, settings: Settings) -> None:
    event = parse_failure_event(message, parse_error, settings)
    if _event_already_recorded(path, str(event["event_id"])):
        return
    JsonlQueue(path).enqueue(event)


def parse_failure_event_id(event: dict[str, Any]) -> str:
    existing = event.get("event_id")
    if existing:
        return str(existing)
    identity = {
        "gmail_message_id": event.get("gmail_message_id"),
        "parse_error": event.get("parse_error"),
        "sender": event.get("sender"),
        "subject": event.get("subject"),
    }
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return f"parse_failure_{digest}"


def parse_failure_companion_path(path: Path, kind: str) -> Path:
    return path.with_name(f"{path.stem}.{kind}{path.suffix}")


def _event_already_recorded(path: Path, event_id: str) -> bool:
    candidates = (
        path,
        path.with_suffix(path.suffix + ".processing"),
        parse_failure_companion_path(path, "handled"),
        parse_failure_companion_path(path, "failed"),
    )
    for candidate in candidates:
        if not candidate.exists():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                recorded = json.loads(line)
            except json.JSONDecodeError:
                continue
            if parse_failure_event_id(recorded) == event_id:
                return True
    return False
