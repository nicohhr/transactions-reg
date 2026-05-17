from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.gmail_labels import ensure_transaction_label
from finance_tracker.google_runtime import build_gmail_client, build_sheets_writer, google_oauth_credentials, live_runtime_enabled
from finance_tracker.state import JsonStateStore


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Bootstrap the Gmail label and Google Sheet tabs")
    parser.add_argument("--dry-run-out", default="./out")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    credentials = google_oauth_credentials()
    if not live_runtime_enabled(settings.sheet_id, credentials):
        print(
            json.dumps(
                {
                    "live_runtime": False,
                    "sheet_id": settings.sheet_id,
                    "gmail_label": settings.gmail_label,
                    "gmail_label_id": settings.gmail_label_id,
                    "pubsub_topic": settings.pubsub_topic,
                },
                sort_keys=True,
            )
        )
        return

    gmail = build_gmail_client(credentials)
    label_id = ensure_transaction_label(gmail, settings)
    build_sheets_writer(settings.sheet_id, Path(args.dry_run_out), credentials)
    JsonStateStore(settings.state_path).load()
    print(
        json.dumps(
            {
                "live_runtime": True,
                "sheet_id": settings.sheet_id,
                "gmail_label": settings.gmail_label,
                "gmail_label_id": label_id,
                "pubsub_topic": settings.pubsub_topic,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
