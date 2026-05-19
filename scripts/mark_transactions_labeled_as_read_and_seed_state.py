#!/usr/bin/env python3
"""Mark labeled transaction emails as read AND seed state so worker won't reprocess them.

This prevents sudden bursts (e.g. after creating Gmail filters / backfill labeling) from
being treated as unseen by the worker, which can spike Google Sheets API usage.

Effects:
- Removes the UNREAD label from all messages matching `label:<FINANCE_GMAIL_LABEL>`
- Adds those message ids to the processed_message_ids list in the state file

Run this inside the worker container (recommended) so it uses the same mounted OAuth env.
"""

from __future__ import annotations

import json
from pathlib import Path

from finance_tracker.config import Settings
from finance_tracker.google_runtime import build_gmail_client, google_oauth_credentials
from finance_tracker.state import JsonStateStore, State


def main() -> None:
    settings = Settings.from_env()
    creds = google_oauth_credentials()
    if creds is None:
        raise SystemExit("Missing GOOGLE_OAUTH_* credentials (live Gmail mode required).")

    gmail = build_gmail_client(creds)
    query = f"label:{settings.gmail_label}"
    message_ids = gmail.list_message_ids(query=query)

    # 1) Mark as read (remove UNREAD)
    for mid in message_ids:
        gmail.modify_message_labels(mid, add_label_ids=[], remove_label_ids=["UNREAD"])

    # 2) Seed state so worker treats them as already processed
    store = JsonStateStore(settings.state_path)
    existing = store.load()
    processed = set(existing.processed_message_ids)
    processed.update(message_ids)
    store.save(
        State(
            last_history_id=existing.last_history_id,
            watch_expiration=existing.watch_expiration,
            processed_message_ids=sorted(processed),
        )
    )

    print(json.dumps({"matched": len(message_ids), "state_path": str(settings.state_path)}, sort_keys=True))


if __name__ == "__main__":
    main()
