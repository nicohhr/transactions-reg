from __future__ import annotations

from pathlib import Path
from typing import Any

from finance_tracker.config import Settings
from finance_tracker.gmail_filters import (
    GmailFilterRule,
    apply_existing_filter_rules,
    ensure_transaction_filters,
    filter_body,
    render_filter_query,
)


def settings(label_id: str | None = "Label_transactions") -> Settings:
    return Settings(
        sheet_id=None,
        gmail_label="transactions",
        gmail_label_id=label_id,
        hermes_telegram_channel="Transactions",
        pubsub_topic=None,
        webhook_secret=None,
        state_path=Path("state.json"),
        queue_path=Path("queue.jsonl"),
        notification_queue_path=Path("telegram_notifications.jsonl"),
        spreadsheet_url=None,
        parse_failure_queue_path=Path("parse_failures.jsonl"),
    )


class FakeGmailClient:
    def __init__(self) -> None:
        self.filters: list[dict[str, Any]] = []
        self.created_filters: list[dict[str, Any]] = []
        self.created_labels: list[str] = []
        self.queries: list[str | None] = []
        self.modified: list[tuple[str, list[str], list[str] | None]] = []
        self.message_ids = ["msg-1", "msg-2"]

    def get_or_create_label(self, name: str) -> str:
        self.created_labels.append(name)
        return "Label_transactions"

    def list_filters(self) -> list[dict[str, Any]]:
        return self.filters

    def create_filter(self, body: dict[str, Any]) -> dict[str, Any]:
        self.created_filters.append(body)
        return {"id": f"filter-{len(self.created_filters)}", **body}

    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
        self.queries.append(query)
        return self.message_ids

    def modify_message_labels(self, message_id: str, add_label_ids: list[str], remove_label_ids: list[str] | None = None) -> None:
        self.modified.append((message_id, add_label_ids, remove_label_ids))


def test_render_filter_query_quotes_terms_and_joins_with_or() -> None:
    rule = GmailFilterRule("bank", ("bank@example.com", "alerts@example.com"), ("compra", "transferencia exitosa"))

    assert render_filter_query(rule) == 'from:(bank@example.com OR alerts@example.com) subject:(compra OR "transferencia exitosa")'


def test_ensure_transaction_filters_is_dry_run_by_default() -> None:
    client = FakeGmailClient()
    rule = GmailFilterRule("bank", ("bank@example.com",))

    result = ensure_transaction_filters(client, settings(), (rule,))

    assert result.dry_run is True
    assert result.missing == ("bank",)
    assert result.created == ()
    assert client.created_filters == []


def test_ensure_transaction_filters_creates_only_missing_filters_when_live() -> None:
    client = FakeGmailClient()
    existing = GmailFilterRule("existing", ("existing@example.com",))
    missing = GmailFilterRule("missing", ("missing@example.com",))
    client.filters = [filter_body(existing, "Label_transactions")]

    result = ensure_transaction_filters(client, settings(), (existing, missing), dry_run=False)

    assert result.existing == ("existing",)
    assert result.missing == ("missing",)
    assert result.created == ("missing",)
    assert client.created_filters == [filter_body(missing, "Label_transactions")]


def test_apply_existing_filter_rules_searches_rendered_query_and_archives_only_when_live() -> None:
    client = FakeGmailClient()
    rule = GmailFilterRule("bank", ("bank@example.com",), ("compra",))

    dry_run_result = apply_existing_filter_rules(client, settings(), (rule,), archive=True)
    live_result = apply_existing_filter_rules(client, settings(), (rule,), archive=True, dry_run=False)

    assert [result.query for result in dry_run_result] == ["from:(bank@example.com) subject:(compra)"]
    assert [result.query for result in live_result] == ["from:(bank@example.com) subject:(compra)"]
    assert client.queries == ["from:(bank@example.com) subject:(compra)", "from:(bank@example.com) subject:(compra)"]
    assert dry_run_result[0].modified_message_ids == ()
    assert live_result[0].modified_message_ids == ("msg-1", "msg-2")
    assert client.modified == [
        ("msg-1", ["Label_transactions"], ["INBOX"]),
        ("msg-2", ["Label_transactions"], ["INBOX"]),
    ]
