from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.google_runtime import build_runtime_clients, google_oauth_credentials, live_runtime_enabled
from finance_tracker.notifications import build_telegram_sender
from finance_tracker.state import JsonStateStore
from finance_tracker.worker_loop import sync_labeled_messages


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run a one-shot sync against labeled Gmail messages")
    parser.add_argument("--dry-run-out", default="./out")
    parser.add_argument("--after", help="Only sync messages received on or after this Gmail date")
    parser.add_argument("--before", help="Only sync messages received before this Gmail date")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    credentials = google_oauth_credentials()
    if not live_runtime_enabled(settings.sheet_id, credentials):
        print("processed=0")
        return

    gmail, sheets = build_runtime_clients(settings.sheet_id, Path(args.dry_run_out), credentials)
    telegram_sender = build_telegram_sender(settings.telegram_bot_token, settings.telegram_chat_id)
    processed = sync_labeled_messages(
        settings,
        gmail,
        sheets,
        JsonStateStore(settings.state_path),
        after=args.after,
        before=args.before,
        telegram_sender=telegram_sender,
    )
    print(f"processed={processed}")


if __name__ == "__main__":
    main()
