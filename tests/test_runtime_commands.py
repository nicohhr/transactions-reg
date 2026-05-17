from __future__ import annotations

from finance_tracker.cli import bootstrap as bootstrap_cli
from finance_tracker.cli import sync as sync_cli


def test_bootstrap_is_safe_without_live_runtime(monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "")
    monkeypatch.setattr(bootstrap_cli, "google_oauth_credentials", lambda: None)

    bootstrap_cli.main([])

    output = capsys.readouterr().out.strip()
    assert '"live_runtime": false' in output


def test_sync_is_safe_without_live_runtime(monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "")
    monkeypatch.setattr(sync_cli, "google_oauth_credentials", lambda: None)

    sync_cli.main([])

    assert capsys.readouterr().out.strip() == "processed=0"


def test_sync_forwards_optional_date_bounds(monkeypatch, capsys) -> None:
    calls = {}

    monkeypatch.setenv("FINANCE_SHEET_ID", "sheet-id")
    monkeypatch.setattr(sync_cli, "google_oauth_credentials", lambda: object())
    monkeypatch.setattr(sync_cli, "live_runtime_enabled", lambda sheet_id, credentials: True)
    monkeypatch.setattr(sync_cli, "build_runtime_clients", lambda sheet_id, dry_run_out, credentials: ("gmail", "sheets"))
    monkeypatch.setattr(sync_cli, "build_telegram_sender", lambda bot_token, chat_id: "telegram-sender")

    def fake_sync_labeled_messages(
        settings,
        gmail,
        sheets,
        state_store,
        dedupe=None,
        after=None,
        before=None,
        telegram_sender=None,
        notification_queue=None,
    ):
        calls["args"] = (settings, gmail, sheets, state_store, dedupe, after, before, telegram_sender, notification_queue)
        return 3

    monkeypatch.setattr(sync_cli, "sync_labeled_messages", fake_sync_labeled_messages)

    sync_cli.main(["--after", "2026/01/01", "--before", "2026/02/01"])

    assert capsys.readouterr().out.strip() == "processed=3"
    assert calls["args"][5:7] == ("2026/01/01", "2026/02/01")
    assert calls["args"][7] == "telegram-sender"
