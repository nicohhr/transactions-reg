from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from finance_tracker.config import Settings


flask = pytest.importorskip("flask")

from finance_tracker.state import JsonlQueue
from finance_tracker.webhook_app import create_app


def test_pubsub_push_verifies_secret_and_enqueues(tmp_path: Path) -> None:
    settings = Settings(
        sheet_id=None,
        gmail_label="transactions",
        gmail_label_id=None,
        hermes_telegram_channel="Transactions",
        pubsub_topic=None,
        webhook_secret="secret",
        state_path=tmp_path / "state.json",
        queue_path=tmp_path / "queue.jsonl",
        notification_queue_path=tmp_path / "telegram_notifications.jsonl",
        spreadsheet_url=None,
        parse_failure_queue_path=tmp_path / "parse_failures.jsonl",
    )
    app = create_app(settings=settings, queue=JsonlQueue(settings.queue_path))
    client = app.test_client()
    payload = {
        "message": {
            "messageId": "pubsub-1",
            "publishTime": "2026-01-01T00:00:00Z",
            "data": base64.b64encode(json.dumps({"historyId": "10"}).encode("utf-8")).decode("ascii"),
        }
    }

    response = client.post("/pubsub/push", json=payload, headers={"X-Webhook-Secret": "secret"})

    assert response.status_code == 200
    assert response.get_json() == {"status": "queued"}
    assert JsonlQueue(settings.queue_path).drain()[0]["historyId"] == "10"


def test_pubsub_push_rejects_invalid_secret(tmp_path: Path) -> None:
    settings = Settings(
        sheet_id=None,
        gmail_label="transactions",
        gmail_label_id=None,
        hermes_telegram_channel="Transactions",
        pubsub_topic=None,
        webhook_secret="secret",
        state_path=tmp_path / "state.json",
        queue_path=tmp_path / "queue.jsonl",
        notification_queue_path=tmp_path / "telegram_notifications.jsonl",
        spreadsheet_url=None,
        parse_failure_queue_path=tmp_path / "parse_failures.jsonl",
    )
    app = create_app(settings=settings, queue=JsonlQueue(settings.queue_path))

    response = app.test_client().post("/pubsub/push", json={}, headers={"X-Webhook-Secret": "wrong"})

    assert response.status_code == 403


def test_pubsub_push_rejects_malformed_payload(tmp_path: Path) -> None:
    settings = Settings(
        sheet_id=None,
        gmail_label="transactions",
        gmail_label_id=None,
        hermes_telegram_channel="Transactions",
        pubsub_topic=None,
        webhook_secret="secret",
        state_path=tmp_path / "state.json",
        queue_path=tmp_path / "queue.jsonl",
        notification_queue_path=tmp_path / "telegram_notifications.jsonl",
        spreadsheet_url=None,
        parse_failure_queue_path=tmp_path / "parse_failures.jsonl",
    )
    app = create_app(settings=settings, queue=JsonlQueue(settings.queue_path))

    response = app.test_client().post(
        "/pubsub/push",
        json={"message": {"data": "@@not-base64@@"}},
        headers={"X-Webhook-Secret": "secret"},
    )

    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid Pub/Sub message payload"}
