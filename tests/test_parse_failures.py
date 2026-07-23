from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import subprocess

import pytest

from finance_tracker.cli.drain_parse_failures import MAX_PROMPT_CHARS, main
from finance_tracker.config import Settings
from finance_tracker.models import EmailMessage
from finance_tracker.notifications import TransactionNotificationQueue
from finance_tracker.parse_failures import parse_failure_companion_path
from finance_tracker.state import JsonStateStore, JsonlQueue, State
from finance_tracker.worker_loop import sync_labeled_messages


def _fixture_text(name: str) -> str:
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


class FakeSheetsWriter:
    def __init__(self) -> None:
        self.raw_rows: list[str] = []

    def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None:
        self.raw_rows.append(f"{message.gmail_message_id}:{parse_status}:{error or ''}")

    def upsert_transaction(self, transaction) -> bool:  # pragma: no cover - not reached in this test
        raise AssertionError("unexpected transaction write")

    def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:  # pragma: no cover
        raise AssertionError("unexpected link write")


class FakeGmailClient:
    def __init__(self, messages: list[EmailMessage] | None = None) -> None:
        self.messages = messages or [
            EmailMessage(
                "msg-unsupported",
                None,
                "12",
                datetime(2026, 5, 16, 10, 0),
                "Other <other@example.com>",
                "Hello",
                "noise body",
                "snippet text",
            )
        ]

    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None):
        return [message.gmail_message_id for message in self.messages]

    def get_message(self, message_id: str):
        for message in self.messages:
            if message.gmail_message_id == message_id:
                return message
        raise KeyError(message_id)

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None):
        return self.messages

    def history_since(self, history_id: str):  # pragma: no cover - protocol compatibility only
        return history_id, []


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        sheet_id="sheet-id",
        gmail_label="transactions",
        gmail_label_id=None,
        hermes_telegram_channel="Transactions",
        pubsub_topic=None,
        webhook_secret=None,
        state_path=tmp_path / "state.json",
        queue_path=tmp_path / "queue.jsonl",
        notification_queue_path=tmp_path / "telegram_notifications.jsonl",
        spreadsheet_url="https://docs.google.com/spreadsheets/d/sheet-id/edit",
        parse_failure_queue_path=tmp_path / "parse_failures.jsonl",
    )


def test_sync_labeled_messages_enqueues_parse_failure_event(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = FakeGmailClient()
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(settings.state_path)

    processed = sync_labeled_messages(
        settings,
        client,
        sheets,
        state_store,
        notification_queue=TransactionNotificationQueue(settings.notification_queue_path, settings.spreadsheet_url),
    )

    events = JsonlQueue(settings.parse_failure_queue_path).drain()
    assert processed == 0
    assert sheets.raw_rows == ["msg-unsupported:pending:", "msg-unsupported:failed:unsupported provider"]
    assert state_store.load().processed_message_ids == ["msg-unsupported"]
    assert events[0]["event_type"] == "parse_failure"
    assert events[0]["gmail_message_id"] == "msg-unsupported"
    assert events[0]["received_at"] == "2026-05-16T10:00:00"
    assert events[0]["sender"] == "Other <other@example.com>"
    assert events[0]["subject"] == "Hello"
    assert events[0]["body"] == "noise body"
    assert events[0]["snippet"] == "snippet text"
    assert events[0]["parse_error"] == "unsupported provider"
    assert events[0]["context"]["sheet_id"] == "sheet-id"
    assert events[0]["context"]["parse_failure_queue_path"] == str(settings.parse_failure_queue_path)


def test_repeated_polls_do_not_repeat_raw_rows_or_parse_failure_events(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = FakeGmailClient()
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(settings.state_path)

    for _ in range(2):
        assert sync_labeled_messages(settings, client, sheets, state_store) == 0

    queued = settings.parse_failure_queue_path.read_text(encoding="utf-8").splitlines()
    assert len(queued) == 1
    assert sheets.raw_rows == ["msg-unsupported:pending:", "msg-unsupported:failed:unsupported provider"]
    assert state_store.load().processed_message_ids == ["msg-unsupported"]


def test_queue_write_error_does_not_mark_failed_message_handled(monkeypatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    state_store = JsonStateStore(settings.state_path)

    def fail_enqueue(*args, **kwargs) -> None:
        raise PermissionError("queue is not writable")

    monkeypatch.setattr("finance_tracker.worker.enqueue_parse_failure", fail_enqueue)
    with pytest.raises(PermissionError, match="queue is not writable"):
        sync_labeled_messages(settings, FakeGmailClient(), FakeSheetsWriter(), state_store)

    assert state_store.load().processed_message_ids == []


def test_supported_message_does_not_create_parse_failure_event(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    message = EmailMessage(
        "msg-supported",
        None,
        "13",
        datetime(2026, 5, 16, 10, 0),
        "MACH <contacto@mail.machbank.cl>",
        "Tu compra con MACH",
        _fixture_text("mach_purchase.txt"),
    )
    client = FakeGmailClient([message])
    state_store = JsonStateStore(settings.state_path)

    class SuccessfulSheetsWriter(FakeSheetsWriter):
        def upsert_transaction(self, transaction) -> bool:
            return True

        def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:
            return None

    assert sync_labeled_messages(settings, client, SuccessfulSheetsWriter(), state_store) == 1
    assert not settings.parse_failure_queue_path.exists()
    assert state_store.load().processed_message_ids == ["msg-supported"]


def test_drain_parse_failures_spawns_hermes_from_repo_root(monkeypatch, tmp_path, capsys) -> None:
    queue_path = tmp_path / "parse_failures.jsonl"
    monkeypatch.setenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", str(queue_path))
    monkeypatch.setenv("FINANCE_SHEET_ID", "sheet-id")
    monkeypatch.setenv("FINANCE_GMAIL_LABEL", "transactions")
    monkeypatch.setenv("FINANCE_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("FINANCE_QUEUE_PATH", str(tmp_path / "queue.jsonl"))
    monkeypatch.setenv("FINANCE_NOTIFICATION_QUEUE_PATH", str(tmp_path / "telegram_notifications.jsonl"))

    JsonlQueue(queue_path).enqueue(
        {
            "event_type": "parse_failure",
            "gmail_message_id": "msg-1",
            "sender": "Bank <bank@example.com>",
            "subject": "Compra",
            "body": "body text " * 5_000,
            "snippet": "snippet",
            "parse_error": "unsupported provider",
            "context": {"sheet_id": "sheet-id", "secret_token": "must-not-leak"},
        }
    )

    calls: list[tuple[list[str], Path, bool]] = []

    def fake_run(args, cwd=None, check=None):
        calls.append((list(args), cwd, check))
        return subprocess.CompletedProcess(args=args, returncode=0)

    monkeypatch.setattr("finance_tracker.cli.drain_parse_failures.subprocess.run", fake_run)

    main([])

    output = capsys.readouterr().out.strip()
    assert output == "processed=1"
    assert calls[0][0][:10] == [
        "hermes",
        "--yolo",
        "--accept-hooks",
        "--provider",
        "openai-codex",
        "-m",
        "openai/gpt-5.4-mini",
        "--skills",
        "codex,hermes-agent",
        "-z",
    ]
    assert calls[0][1] == Path(__file__).resolve().parents[1]
    assert calls[0][2] is True
    prompt = calls[0][0][10]
    assert "Delegate parser implementation and test edits to Codex" in prompt
    assert "./.venv/bin/pytest -q" in prompt
    assert "msg-1" in prompt
    assert "[truncated " in prompt
    assert "must-not-leak" not in prompt
    assert len(prompt) <= MAX_PROMPT_CHARS
    assert not queue_path.exists()
    handled = JsonlQueue(parse_failure_companion_path(queue_path, "handled")).drain()
    assert handled[0]["status"] == "handled"
    assert handled[0]["gmail_message_id"] == "msg-1"


def test_drain_failure_keeps_event_for_safe_retry(monkeypatch, tmp_path) -> None:
    queue_path = tmp_path / "parse_failures.jsonl"
    monkeypatch.setenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", str(queue_path))
    JsonlQueue(queue_path).enqueue(
        {
            "event_type": "parse_failure",
            "gmail_message_id": "msg-retry",
            "subject": "Compra",
            "body": "body text",
            "parse_error": "missing field",
        }
    )

    def failing_run(args, cwd=None, check=None):
        raise subprocess.CalledProcessError(returncode=2, cmd=args)

    monkeypatch.setattr("finance_tracker.cli.drain_parse_failures.subprocess.run", failing_run)
    with pytest.raises(SystemExit, match="1"):
        main(["--max-attempts", "2"])

    processing_path = queue_path.with_suffix(queue_path.suffix + ".processing")
    retriable = json.loads(processing_path.read_text(encoding="utf-8"))
    assert retriable["gmail_message_id"] == "msg-retry"
    assert retriable["repair_attempts"] == 1
    assert not parse_failure_companion_path(queue_path, "handled").exists()
    assert not parse_failure_companion_path(queue_path, "failed").exists()

    monkeypatch.setattr(
        "finance_tracker.cli.drain_parse_failures.subprocess.run",
        lambda args, cwd=None, check=None: subprocess.CompletedProcess(args=args, returncode=0),
    )
    main(["--max-attempts", "2"])

    assert not processing_path.exists()
    handled = JsonlQueue(parse_failure_companion_path(queue_path, "handled")).drain()
    assert handled[0]["status"] == "handled"
    assert handled[0]["gmail_message_id"] == "msg-retry"


def test_drain_moves_repeated_failure_to_failed_receipts(monkeypatch, tmp_path) -> None:
    queue_path = tmp_path / "parse_failures.jsonl"
    monkeypatch.setenv("FINANCE_PARSE_FAILURE_QUEUE_PATH", str(queue_path))
    JsonlQueue(queue_path).enqueue(
        {
            "event_type": "parse_failure",
            "gmail_message_id": "msg-dead-letter",
            "subject": "Compra",
            "body": "body text",
            "parse_error": "missing field",
        }
    )

    def failing_run(args, cwd=None, check=None):
        raise subprocess.CalledProcessError(returncode=2, cmd=args)

    monkeypatch.setattr("finance_tracker.cli.drain_parse_failures.subprocess.run", failing_run)
    with pytest.raises(SystemExit, match="1"):
        main(["--max-attempts", "1"])

    assert not queue_path.with_suffix(queue_path.suffix + ".processing").exists()
    failed = JsonlQueue(parse_failure_companion_path(queue_path, "failed")).drain()
    assert failed[0]["status"] == "failed"
    assert failed[0]["attempts"] == 1
    assert failed[0]["body"] == "body text"
