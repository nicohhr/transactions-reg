from __future__ import annotations

import json

from finance_tracker.cli.drain_telegram_notifications import main
from finance_tracker.config import Settings, spreadsheet_url_for_id
from finance_tracker.notifications import format_telegram_message
from finance_tracker.state import JsonlQueue


def test_spreadsheet_url_defaults_from_sheet_id() -> None:
    assert spreadsheet_url_for_id("abc123") == "https://docs.google.com/spreadsheets/d/abc123/edit"


def test_settings_reads_notification_queue_and_spreadsheet_url(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "sheet-id")
    monkeypatch.setenv("FINANCE_NOTIFICATION_QUEUE_PATH", str(tmp_path / "notifications.jsonl"))
    monkeypatch.setenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", str(tmp_path / "parse_failures.jsonl"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat-id")
    monkeypatch.delenv("FINANCE_SPREADSHEET_URL", raising=False)

    settings = Settings.from_env()

    assert settings.notification_queue_path == tmp_path / "notifications.jsonl"
    assert settings.parse_failure_queue_path == tmp_path / "parse_failures.jsonl"
    assert settings.spreadsheet_url == "https://docs.google.com/spreadsheets/d/sheet-id/edit"
    assert settings.telegram_bot_token == "bot-token"
    assert settings.telegram_chat_id == "chat-id"


def test_drain_telegram_notifications_prints_messages_and_acks(monkeypatch, tmp_path, capsys) -> None:
    queue_path = tmp_path / "telegram_notifications.jsonl"
    monkeypatch.setenv("FINANCE_NOTIFICATION_QUEUE_PATH", str(queue_path))
    JsonlQueue(queue_path).enqueue(
        {
            "canonical_id": "txn_1",
            "amount": 1234,
            "currency": "CLP",
            "merchant": "Store",
            "transaction_at": "2026-01-01T00:00:00+00:00",
            "cashflow_effect": "expense",
            "spreadsheet_url": "https://docs.google.com/spreadsheets/d/sheet-id/edit",
        }
    )

    main([])

    output = capsys.readouterr().out
    assert "New transaction: CLP 1234" in output
    assert "Sheet: https://docs.google.com/spreadsheets/d/sheet-id/edit" in output
    assert not queue_path.exists()


def test_drain_telegram_notifications_is_silent_when_empty(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("FINANCE_NOTIFICATION_QUEUE_PATH", str(tmp_path / "missing.jsonl"))

    main([])

    assert capsys.readouterr().out == ""


def test_format_telegram_message_is_deterministic() -> None:
    event = json.loads(
        '{"canonical_id":"txn_1","amount":100,"currency":"CLP","counterparty_name":"Alice","cashflow_effect":"income"}'
    )

    assert format_telegram_message(event).splitlines() == [
        "New transaction: CLP 100",
        "Where: Alice",
        "When: unknown time",
        "Type: income",
        "ID: txn_1",
    ]
