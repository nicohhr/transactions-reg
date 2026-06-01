from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from finance_tracker.cli import ensure_gmail_filters as cli
from finance_tracker.config import Settings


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


def test_ensure_gmail_filters_defaults_to_dry_run_and_does_not_create_filters(monkeypatch, capsys) -> None:
    fake_client = FakeGmailClient()
    monkeypatch.setattr(cli.Settings, "from_env", staticmethod(lambda: settings()))
    monkeypatch.setattr(cli, "google_oauth_credentials", lambda: None)
    monkeypatch.setattr(cli, "build_gmail_client", lambda credentials: fake_client)

    cli.main([])

    summary = json.loads(capsys.readouterr().out)
    assert summary["live_runtime"] is False
    assert summary["future_filters"]["dry_run"] is True
    assert summary["future_filters"]["missing"] == ["tenpo", "mach", "global66"]
    assert fake_client.created_filters == []
    assert fake_client.modified == []
    assert fake_client.created_labels == []


def test_ensure_gmail_filters_applies_flags_in_live_mode(monkeypatch, capsys) -> None:
    fake_client = FakeGmailClient()
    fake_client.filters = [
        {
            "criteria": {"query": 'from:(no-reply@tenpo.cl) subject:(compra OR transferencia)'},
            "action": {"addLabelIds": ["Label_transactions"], "removeLabelIds": ["INBOX"]},
        }
    ]
    monkeypatch.setattr(cli.Settings, "from_env", staticmethod(lambda: settings(label_id=None)))
    monkeypatch.setattr(cli, "google_oauth_credentials", lambda: object())
    monkeypatch.setattr(cli, "build_gmail_client", lambda credentials: fake_client)

    cli.main(["--live", "--apply-existing", "--archive-future", "--archive-existing"])

    summary = json.loads(capsys.readouterr().out)
    assert summary["live_runtime"] is True
    assert summary["future_filters"]["dry_run"] is False
    assert summary["future_filters"]["missing"] == ["mach", "global66"]
    assert summary["future_filters"]["created"] == ["mach", "global66"]
    assert summary["existing_filters"][0]["rule_name"] == "tenpo"
    assert fake_client.created_labels == ["transactions"]
    assert len(fake_client.created_filters) == 2
    assert fake_client.modified == [
        ("msg-1", ["Label_transactions"], ["INBOX"]),
        ("msg-2", ["Label_transactions"], ["INBOX"]),
        ("msg-1", ["Label_transactions"], ["INBOX"]),
        ("msg-2", ["Label_transactions"], ["INBOX"]),
        ("msg-1", ["Label_transactions"], ["INBOX"]),
        ("msg-2", ["Label_transactions"], ["INBOX"]),
    ]
