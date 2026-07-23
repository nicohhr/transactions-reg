from __future__ import annotations

from pathlib import Path
from typing import cast

from finance_tracker.config import Settings
from finance_tracker.models import CanonicalTransaction, EmailMessage
from finance_tracker.notifications import TelegramSender
from finance_tracker.state import JsonStateStore, JsonlQueue, State
from finance_tracker.worker import ingest_messages, process_notifications
from finance_tracker.worker_loop import run_worker_iteration, sync_labeled_messages

def _fixture_text(name: str) -> str:
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def _message(message_id: str, history_id: str, subject: str, body: str) -> EmailMessage:
    return EmailMessage(message_id, None, history_id, None, "Tenpo <no-reply@tenpo.cl>", subject, body)


class FakeGmailClient:
    def __init__(self) -> None:
        self.queries: list[tuple[str | None, str | None, str | None]] = []
        self.fetched_message_ids: list[str] = []
        self.messages = [
            _message("msg-2", "11", "Comprobante de transferencia exitoso - Tenpo", _fixture_text("tenpo_transfer_out.txt")),
            _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
        ]

    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
        self.queries.append((query, after, before))
        return [message.gmail_message_id for message in self.messages]

    def get_message(self, message_id: str) -> EmailMessage:
        self.fetched_message_ids.append(message_id)
        for message in self.messages:
            if message.gmail_message_id == message_id:
                return message
        raise KeyError(message_id)

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
        self.queries.append((query, after, before))
        return self.messages

    def history_since(self, history_id: str):  # pragma: no cover - protocol compatibility only
        return history_id, []

    def watch(self, label_id: str, topic: str) -> dict[str, str]:
        raise AssertionError("not used in worker loop tests")

    def get_or_create_label(self, name: str) -> str:
        raise AssertionError("not used in worker loop tests")

    def modify_message_labels(self, message_id: str, add_label_ids: list[str], remove_label_ids: list[str] | None = None) -> None:
        raise AssertionError("not used in worker loop tests")

    def list_filters(self) -> list[dict[str, object]]:
        raise AssertionError("not used in worker loop tests")

    def create_filter(self, body: dict[str, object]) -> dict[str, object]:
        raise AssertionError("not used in worker loop tests")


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


class FakeTelegramSender:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    def send_new_transaction(self, transaction: CanonicalTransaction, message: EmailMessage, spreadsheet_url: str | None) -> None:
        self.calls.append((transaction.canonical_id, message.gmail_message_id, spreadsheet_url))


class FakeSheetsWriterNoInsert(FakeSheetsWriter):
    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
        self.transactions.append(transaction.canonical_id)
        return False


class FakeRateLimitError(Exception):
    def __init__(self) -> None:
        super().__init__("rate limited")
        self.resp = type("Resp", (), {"status": 429})()


class FakeSheetsWriter429OnSecondUpsert(FakeSheetsWriter):
    def __init__(self) -> None:
        super().__init__()
        self.upsert_calls = 0

    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
        self.upsert_calls += 1
        if self.upsert_calls == 2:
            raise FakeRateLimitError()
        return super().upsert_transaction(transaction)


class EmptyQueue:
    def __init__(self) -> None:
        self.acked: list[object] = []

    def claim(self):
        return [], None

    def ack(self, source_path) -> None:
        self.acked.append(source_path)


def settings(tmp_path: Path, max_messages_per_iteration: int = 20) -> Settings:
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
        max_messages_per_iteration=max_messages_per_iteration,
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


def test_sync_labeled_messages_caps_messages_per_iteration_before_fetching(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages.append(_message("msg-3", "12", "Compra", _fixture_text("tenpo_purchase.txt")))
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(settings(tmp_path, max_messages_per_iteration=1), client, sheets, state_store)

    assert processed == 1
    assert client.fetched_message_ids == ["msg-2"]
    assert state_store.load().processed_message_ids == ["msg-2"]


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
    assert client.fetched_message_ids == ["msg-3"]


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
    assert state.processed_message_ids == ["msg-1", "msg-unsupported"]
    assert sheets.raw_rows == [
        "msg-1:pending:",
        "msg-unsupported:pending:",
        "msg-unsupported:failed:unsupported provider",
    ]


def test_sync_labeled_messages_sends_one_notification_for_one_inserted_transaction(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [
        _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
    ]
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")
    telegram_sender = FakeTelegramSender()

    processed = sync_labeled_messages(
        settings(tmp_path),
        client,
        sheets,
        state_store,
        telegram_sender=cast(TelegramSender, telegram_sender),
    )

    assert processed == 1
    assert len(telegram_sender.calls) == 1
    assert telegram_sender.calls[0][2] == "https://docs.google.com/spreadsheets/d/sheet-id/edit"


def test_sync_labeled_messages_does_not_send_when_transaction_is_not_inserted(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [_message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt"))]
    sheets = FakeSheetsWriterNoInsert()
    state_store = JsonStateStore(tmp_path / "state.json")
    telegram_sender = FakeTelegramSender()

    processed = sync_labeled_messages(
        settings(tmp_path),
        client,
        sheets,
        state_store,
        telegram_sender=cast(TelegramSender, telegram_sender),
    )

    assert processed == 1
    assert telegram_sender.calls == []


def test_sync_labeled_messages_without_telegram_config_does_not_crash(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [_message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt"))]
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(settings(tmp_path), client, sheets, state_store, telegram_sender=None)

    assert processed == 1


def test_sync_labeled_messages_stops_on_sheets_429_but_saves_prior_messages(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = [
        _message("msg-1", "10", "Compra", _fixture_text("tenpo_purchase.txt")),
        _message("msg-2", "11", "Comprobante de transferencia exitoso - Tenpo", _fixture_text("tenpo_transfer_out.txt")),
    ]
    sheets = FakeSheetsWriter429OnSecondUpsert()
    state_store = JsonStateStore(tmp_path / "state.json")

    processed = sync_labeled_messages(settings(tmp_path), client, sheets, state_store)

    state = state_store.load()
    assert processed == 1
    assert state.processed_message_ids == ["msg-1"]
    assert len(sheets.transactions) == 1


def test_run_worker_iteration_does_not_emit_on_empty_poll(tmp_path: Path) -> None:
    client = FakeGmailClient()
    client.messages = []
    sheets = FakeSheetsWriter()
    state_store = JsonStateStore(tmp_path / "state.json")
    queue = EmptyQueue()
    telegram_sender = FakeTelegramSender()

    processed = run_worker_iteration(
        settings(tmp_path),
        client,
        sheets,
        queue,
        state_store,
        live_enabled=True,
        telegram_sender=cast(TelegramSender, telegram_sender),
    )

    assert processed == 0
    assert telegram_sender.calls == []


def test_run_worker_iteration_skips_queue_and_google_clients_when_live_runtime_is_disabled(tmp_path: Path) -> None:
    class GuardedGmailClient:
        def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
            raise AssertionError("dry-run worker iteration should not list Gmail messages")

        def get_message(self, message_id: str) -> EmailMessage:
            raise AssertionError("dry-run worker iteration should not fetch Gmail messages")

        def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
            raise AssertionError("dry-run worker iteration should not list Gmail messages")

        def history_since(self, history_id: str):
            raise AssertionError("dry-run worker iteration should not inspect Gmail history")

        def watch(self, label_id: str, topic: str) -> dict[str, str]:
            raise AssertionError("dry-run worker iteration should not create Gmail watches")

        def get_or_create_label(self, name: str) -> str:
            raise AssertionError("dry-run worker iteration should not create Gmail labels")

        def modify_message_labels(self, message_id: str, add_label_ids: list[str], remove_label_ids: list[str] | None = None) -> None:
            raise AssertionError("dry-run worker iteration should not modify Gmail labels")

        def list_filters(self) -> list[dict[str, object]]:
            raise AssertionError("dry-run worker iteration should not list Gmail filters")

        def create_filter(self, body: dict[str, object]) -> dict[str, object]:
            raise AssertionError("dry-run worker iteration should not create Gmail filters")

    class GuardedSheetsWriter:
        def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None:
            raise AssertionError("dry-run worker iteration should not append raw email rows")

        def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
            raise AssertionError("dry-run worker iteration should not upsert transactions")

        def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:
            raise AssertionError("dry-run worker iteration should not link emails")

    class GuardedTelegramSender:
        def send_new_transaction(self, transaction: CanonicalTransaction, message: EmailMessage, spreadsheet_url: str | None) -> None:
            raise AssertionError("dry-run worker iteration should not send Telegram notifications")

    processed = run_worker_iteration(
        settings(tmp_path),
        GuardedGmailClient(),
        GuardedSheetsWriter(),
        JsonlQueue(tmp_path / "queue.jsonl"),
        JsonStateStore(tmp_path / "state.json"),
        live_enabled=False,
        telegram_sender=cast(TelegramSender, GuardedTelegramSender()),
    )

    assert processed == 0
