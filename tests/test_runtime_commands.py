from __future__ import annotations

from finance_tracker import google_runtime
from finance_tracker.cli import bootstrap as bootstrap_cli
from finance_tracker.cli import sync as sync_cli
from finance_tracker.gmail_client import UnconfiguredGmailClient
from finance_tracker.sheets import CsvSheetsWriter


def test_bootstrap_is_safe_without_live_runtime(monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "")
    monkeypatch.setattr(bootstrap_cli, "google_oauth_credentials", lambda: None)

    bootstrap_cli.main([])

    output = capsys.readouterr().out.strip()
    assert '"live_runtime": false' in output


def test_runtime_builders_fall_back_to_local_dry_run_writers(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(google_runtime, "google_oauth_credentials", lambda: None)

    gmail, sheets = google_runtime.build_runtime_clients("sheet-id", tmp_path / "dry-run")
    writer = google_runtime.build_sheets_writer("sheet-id", tmp_path / "other-dry-run")

    assert isinstance(gmail, UnconfiguredGmailClient)
    assert isinstance(sheets, CsvSheetsWriter)
    assert isinstance(writer, CsvSheetsWriter)
    assert (tmp_path / "dry-run").is_dir()
    assert (tmp_path / "other-dry-run").is_dir()


def test_sync_is_safe_without_live_runtime(monkeypatch, capsys) -> None:
    monkeypatch.setenv("FINANCE_SHEET_ID", "")
    monkeypatch.setattr(sync_cli, "google_oauth_credentials", lambda: None)

    sync_cli.main([])

    assert capsys.readouterr().out.strip() == "processed=0"


def test_sync_does_not_initialize_google_clients_without_live_runtime(monkeypatch, capsys) -> None:
    called = {"build_runtime_clients": False}

    monkeypatch.setenv("FINANCE_SHEET_ID", "")
    monkeypatch.setattr(sync_cli, "google_oauth_credentials", lambda: None)

    def forbidden_build_runtime_clients(*args, **kwargs):
        called["build_runtime_clients"] = True
        raise AssertionError("dry-run sync should not build runtime clients")

    monkeypatch.setattr(sync_cli, "build_runtime_clients", forbidden_build_runtime_clients)

    sync_cli.main([])

    assert called["build_runtime_clients"] is False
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
