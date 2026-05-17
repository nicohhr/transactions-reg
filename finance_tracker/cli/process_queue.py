from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.google_runtime import build_runtime_clients, google_oauth_credentials, live_runtime_enabled
from finance_tracker.notifications import build_telegram_sender
from finance_tracker.state import JsonStateStore, JsonlQueue
from finance_tracker.worker import process_notifications


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Process queued Pub/Sub notifications")
    parser.add_argument("--dry-run-out", default="./out")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    queue = JsonlQueue(settings.queue_path)
    credentials = google_oauth_credentials()
    gmail, sheets = build_runtime_clients(settings.sheet_id, Path(args.dry_run_out), credentials)
    if not live_runtime_enabled(settings.sheet_id, credentials):
        print("processed=0")
        return
    telegram_sender = build_telegram_sender(settings.telegram_bot_token, settings.telegram_chat_id)
    notifications, source_path = queue.claim()
    processed = process_notifications(
        notifications,
        gmail,
        sheets,
        JsonStateStore(settings.state_path),
        telegram_sender=telegram_sender,
        parse_failure_queue_path=settings.parse_failure_queue_path,
        settings=settings,
    )
    queue.ack(source_path)
    print(f"processed={processed}")


if __name__ == "__main__":
    main()
