from __future__ import annotations

from pathlib import Path

from finance_tracker.config import Settings
from finance_tracker.gmail_labels import ensure_transaction_label, label_matching_messages
from finance_tracker.gmail_watch import renew_watch
from finance_tracker.models import EmailMessage
from finance_tracker.state import JsonStateStore


def settings(label_id: str | None = None) -> Settings:
    return Settings(
        sheet_id=None,
        gmail_label="transactions",
        gmail_label_id=label_id,
        hermes_telegram_channel="Transactions",
        pubsub_topic="projects/project/topics/gmail-transactions",
        webhook_secret=None,
        state_path=Path("state.json"),
        queue_path=Path("queue.jsonl"),
        notification_queue_path=Path("telegram_notifications.jsonl"),
        spreadsheet_url=None,
        parse_failure_queue_path=Path("parse_failures.jsonl"),
    )


class FakeGmailClient:
    def __init__(self) -> None:
        self.created_labels: list[str] = []
        self.modified: list[tuple[str, list[str]]] = []
        self.queries: list[str | None] = []
        self.watches: list[tuple[str, str]] = []
        self.messages = [EmailMessage("msg-1", None, None, None, "bank@example.com", "Compra", "body")]

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
        self.queries.append(query)
        return self.messages

    def history_since(self, history_id: str) -> tuple[str, list[EmailMessage]]:
        return history_id, []

    def watch(self, label_id: str, topic: str) -> dict[str, str]:
        self.watches.append((label_id, topic))
        return {"historyId": "1", "expiration": "1770000000000"}

    def get_or_create_label(self, name: str) -> str:
        self.created_labels.append(name)
        return "Label_transactions"

    def modify_message_labels(self, message_id: str, add_label_ids: list[str]) -> None:
        self.modified.append((message_id, add_label_ids))


def test_default_gmail_label_is_transactions(monkeypatch) -> None:
    monkeypatch.delenv("FINANCE_GMAIL_LABEL", raising=False)

    assert Settings.from_env().gmail_label == "transactions"


def test_ensure_transaction_label_uses_configured_id_without_creating() -> None:
    client = FakeGmailClient()

    label_id = ensure_transaction_label(client, settings(label_id="existing-id"))

    assert label_id == "existing-id"
    assert client.created_labels == []


def test_label_matching_messages_creates_and_applies_transactions_label() -> None:
    client = FakeGmailClient()

    count = label_matching_messages(client, settings(), query='from:(bank@example.com) newer_than:30d')

    assert count == 1
    assert client.created_labels == ["transactions"]
    assert client.queries == ['from:(bank@example.com) newer_than:30d']
    assert client.modified == [("msg-1", ["Label_transactions"])]


def test_renew_watch_creates_label_when_id_is_not_configured(tmp_path) -> None:
    client = FakeGmailClient()

    response = renew_watch(client, settings(), JsonStateStore(tmp_path / "state.json"))

    assert response["historyId"] == "1"
    assert client.created_labels == ["transactions"]
    assert client.watches == [("Label_transactions", "projects/project/topics/gmail-transactions")]
