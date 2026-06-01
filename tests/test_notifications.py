from __future__ import annotations

import json
import os
import time

from finance_tracker.cli.drain_telegram_notifications import main
from finance_tracker.config import Settings, spreadsheet_url_for_id
from finance_tracker.notifications import build_telegram_sender, format_telegram_message
from finance_tracker.state import JsonlQueue


def test_spreadsheet_url_defaults_from_sheet_id() -> None:
    assert spreadsheet_url_for_id("abc123") == "https://docs.google.com/spreadsheets/d/abc123/edit"


def test_settings_defaults_hermes_telegram_channel_to_transactions(monkeypatch) -> None:
    monkeypatch.delenv("HERMES_TELEGRAM_CHANNEL", raising=False)
    monkeypatch.delenv("FINANCE_HERMES_TELEGRAM_CHANNEL", raising=False)

    assert Settings.from_env().hermes_telegram_channel == "Transactions"


def test_settings_uses_finance_hermes_telegram_channel_override(monkeypatch) -> None:
    monkeypatch.delenv("HERMES_TELEGRAM_CHANNEL", raising=False)
    monkeypatch.setenv("FINANCE_HERMES_TELEGRAM_CHANNEL", "FinanceAlerts")

    assert Settings.from_env().hermes_telegram_channel == "FinanceAlerts"


def test_settings_prefers_bare_hermes_telegram_channel_over_finance_override(monkeypatch) -> None:
    monkeypatch.setenv("HERMES_TELEGRAM_CHANNEL", "Transactions")
    monkeypatch.setenv("FINANCE_HERMES_TELEGRAM_CHANNEL", "FinanceAlerts")

    assert Settings.from_env().hermes_telegram_channel == "Transactions"


def test_telegram_sender_accepts_topic_target() -> None:
    sender = build_telegram_sender("bot-token", "1001800439:119098")

    assert sender is not None
    assert sender.chat_id == "1001800439"
    assert sender.message_thread_id == 119098


def test_telegram_sender_accepts_prefixed_topic_target() -> None:
    sender = build_telegram_sender("bot-token", "telegram:1001800439:119098")

    assert sender is not None
    assert sender.chat_id == "1001800439"
    assert sender.message_thread_id == 119098


def test_settings_reads_notification_queue_and_spreadsheet_url(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "sheet-id")
    monkeypatch.setenv("FINANCE_NOTIFICATION_QUEUE_PATH", str(tmp_path / "notifications.jsonl"))
    monkeypatch.setenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", str(tmp_path / "parse_failures.jsonl"))
    monkeypatch.setenv("HERMES_TELEGRAM_CHANNEL", "Transactions")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat-id")
    monkeypatch.delenv("FINANCE_SPREADSHEET_URL", raising=False)

    settings = Settings.from_env()

    assert settings.notification_queue_path == tmp_path / "notifications.jsonl"
    assert settings.parse_failure_queue_path == tmp_path / "parse_failures.jsonl"
    assert settings.spreadsheet_url == "https://docs.google.com/spreadsheets/d/sheet-id/edit"
    assert settings.hermes_telegram_channel == "Transactions"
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
    assert 'Sheet: <a href="https://docs.google.com/spreadsheets/d/sheet-id/edit">Open sheet</a>' in output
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


def test_format_telegram_message_uses_local_date_and_sheet_link() -> None:
    original_tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/Santiago"
    time.tzset()
    event = {
        "canonical_id": "txn_1",
        "amount": -100,
        "currency": "CLP",
        "merchant": "A&B <Store>",
        "transaction_at": "2026-05-28T01:24:00+00:00",
        "cashflow_effect": "expense",
        "spreadsheet_url": "https://docs.google.com/spreadsheets/d/sheet-id/edit",
    }

    try:
        assert format_telegram_message(event).splitlines() == [
            "New transaction: CLP -100",
            "Where: A&amp;B &lt;Store&gt;",
            "When: 27-05-2026 21:24",
            "Type: expense",
            "ID: txn_1",
            'Sheet: <a href="https://docs.google.com/spreadsheets/d/sheet-id/edit">Open sheet</a>',
        ]
    finally:
        if original_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original_tz
        time.tzset()
