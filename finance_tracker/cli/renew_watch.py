from __future__ import annotations

import argparse
import json
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.gmail_watch import renew_watch
from finance_tracker.google_runtime import build_gmail_client, google_oauth_credentials, live_runtime_enabled
from finance_tracker.state import JsonStateStore


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Renew Gmail watch using configured production Gmail client")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.dry_run:
        print(
            json.dumps(
                {"label": settings.gmail_label, "label_id": settings.gmail_label_id, "topic": settings.pubsub_topic},
                sort_keys=True,
            )
        )
        return
    credentials = google_oauth_credentials()
    if not live_runtime_enabled(settings.sheet_id, credentials):
        print(
            json.dumps(
                {
                    "live_runtime": False,
                    "label": settings.gmail_label,
                    "label_id": settings.gmail_label_id,
                    "topic": settings.pubsub_topic,
                },
                sort_keys=True,
            )
        )
        return
    response = renew_watch(build_gmail_client(credentials), settings, JsonStateStore(settings.state_path))
    print(json.dumps(response, sort_keys=True))


if __name__ == "__main__":
    main()
