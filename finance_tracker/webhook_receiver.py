from __future__ import annotations

import base64
import json
from binascii import Error as BinasciiError
from typing import Any

from finance_tracker.config import Settings
from finance_tracker.state import JsonlQueue


def verify_secret(provided: str | None, expected: str | None) -> bool:
    if not expected:
        return False
    return provided == expected


def decode_pubsub_push(payload: dict[str, Any]) -> dict[str, Any]:
    message = payload.get("message") or {}
    data = message.get("data")
    decoded: dict[str, Any] = {}
    if data:
        try:
            raw = base64.b64decode(data)
            decoded = json.loads(raw.decode("utf-8"))
        except (BinasciiError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid Pub/Sub message payload") from exc
    decoded["pubsub_message_id"] = message.get("messageId")
    decoded["publish_time"] = message.get("publishTime")
    return decoded


def handle_pubsub_push(payload: dict[str, Any], provided_secret: str | None, settings: Settings, queue: JsonlQueue) -> dict[str, str]:
    if not verify_secret(provided_secret, settings.webhook_secret):
        raise PermissionError("invalid webhook secret")
    notification = decode_pubsub_push(payload)
    queue.enqueue(notification)
    return {"status": "queued"}
