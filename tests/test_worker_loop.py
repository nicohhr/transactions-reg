from __future__ import annotations

from pathlib import Path

from finance_tracker.config import Settings
from finance_tracker.models import CanonicalTransaction, EmailMessage
from finance_tracker.notifications import TransactionNotificationQueue
from finance_tracker.state import JsonStateStore, State
from finance_tracker.worker_loop import sync_labeled_messages


def _fixture_text(name: str) -> str:
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def _message(message_id: str, history_id: str, subject: str, body: str) -> EmailMessage:
    return EmailMessage(message_id, None, history_id, None, "Tenpo <no-reply@tenpo.cl>", subject, body)


class FakeGmailClient:
    def __init__(self) -> None:
        self.queries: list[tuple[str | None, str | None, str | None]] = []
        self.messages = [
            _message("msg-2", "11", "Comprobante de transferencia exitoso - Tenpo", _fixture_text("tenpo_transfer_out.txt")),
            _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
        ]

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
        self.queries.append((query, after, before))
        return self.messages

    def history_since(self, history_id: str):  # pragma: no cover - protocol compatibility only
        return history_id, []


class FakeSheetsWriter:
    def __init__(self) -> None:
        self.raw_rows: list[str] = []
        self.transactions: list[str] = []
        self.links: list[tuple[str, str, str]] = []

    def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None:
        self.raw_rows.append(f"{message.gmail_message_id}:{parse_status}:{error or ''}")

    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
        inserted = transaction.canonical_id not in self.transactions
        self.transactions.append(transaction.canonical_id)
        return inserted

    def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:
        self.links.append((gmail_message_id, canonical_id, relationship))


def settings(tmp_path: Path) -> Settings:
    return Settings(
        sheet_id="sheet-id",
        gmail_label="transactions",
        gmail_label_id=None,
        pubsub_topic=None,
        webhook_secret=None,
        state_path=tmp_path / "state.json",
        queue_path=tmp_path / "queue.jsonl",
        notification_queue_path=tmp_path / "telegram_notifications.jsonl",
        spreadsheet_url="https://docs.google.com/spreadsheets/d/sheet-id/edit",
        parse_failure_queue_path=tmp_path / "parse_failures.jsonl",
    )


def test_sync_labeled_messages_processes_all_unseen_messages_and_updates_state(tmp_path: Path) -> None:
    client = FakeGmailClient()
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(settings(tmp_path), client, sheets, state_store)

    state = state_store.load()
    assert processed == 2
    assert client.queries == [("label:transactions", None, None)]
    assert state.last_history_id == "11"
    assert state.processed_message_ids == ["msg-1", "msg-2"]
    assert sheets.raw_rows == ["msg-1:pending:", "msg-2:pending:"]
    assert len(sheets.transactions) == 2
    assert len(sheets.links) == 2


def test_sync_labeled_messages_forwards_optional_date_bounds(tmp_path: Path) -> None:
    client = FakeGmailClient()
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(
        settings(tmp_path),
        client,
        sheets,
        state_store,
        after="2026/01/01",
        before="2026/02/01",
    )

    assert processed == 2
    assert client.queries == [("label:transactions", "2026/01/01", "2026/02/01")]


def test_sync_labeled_messages_skips_already_processed_messages(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages.append(_message("msg-3", "12", "Compra", _fixture_text("tenpo_purchase.txt")))
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")
    state_store.save(State(last_history_id="11", processed_message_ids=["msg-1", "msg-2"]))

    processed = sync_labeled_messages(settings(tmp_path), client, sheets, state_store)

    state = state_store.load()
    assert processed == 1
    assert state.last_history_id == "12"
    assert state.processed_message_ids == ["msg-1", "msg-2", "msg-3"]
    assert sheets.raw_rows == ["msg-3:pending:"]


def test_sync_labeled_messages_continues_after_unparseable_messages(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [
        _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
        EmailMessage("msg-unsupported", None, "12", None, "Other <other@example.com>", "Hello", "noise"),
    ]
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(settings(tmp_path), client, sheets, state_store)

    state = state_store.load()
    assert processed == 1
    assert state.last_history_id == "12"
    assert state.processed_message_ids == ["msg-1"]
    assert sheets.raw_rows == [
        "msg-1:pending:",
        "msg-unsupported:pending:",
        "msg-unsupported:failed:unsupported provider",
    ]


def test_sync_labeled_messages_enqueues_notifications_only_for_inserted_rows(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [
        _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
        _message("msg-2", "11", "Compra", _fixture_text("tenpo_purchase.txt")),
    ]
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")
    notification_path = tmp_path / "telegram_notifications.jsonl"

    processed = sync_labeled_messages(
        settings(tmp_path),
        client,
        sheets,
        state_store,
        notification_queue=TransactionNotificationQueue(
            notification_path,
            "https://docs.google.com/spreadsheets/d/sheet-id/edit",
        ),
    )

    events = notification_path.read_text(encoding="utf-8").splitlines()
    assert processed == 2
    assert len(events) == 1
    assert "https://docs.google.com/spreadsheets/d/sheet-id/edit" in events[0]
