from __future__ import annotations

import argparse
import json
from dataclasses import asdict, replace
from typing import Any, Sequence

from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient
from finance_tracker.gmail_filters import apply_existing_filter_rules, ensure_transaction_filters
from finance_tracker.gmail_labels import ensure_transaction_label
from finance_tracker.google_runtime import build_gmail_client, google_oauth_credentials


class _DryRunGmailClient:
    def __init__(self, label_id: str | None = None) -> None:
        self._label_id = label_id
        self.created_filters: list[dict[str, Any]] = []
        self.modified_messages: list[tuple[str, list[str], list[str] | None]] = []

    def get_or_create_label(self, name: str) -> str:
        return self._label_id or f"Label_{name}"

    def list_filters(self) -> list[dict[str, Any]]:
        return []

    def create_filter(self, body: dict[str, Any]) -> dict[str, Any]:
        self.created_filters.append(body)
        return body

    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
        return []

    def modify_message_labels(self, message_id: str, add_label_ids: list[str], remove_label_ids: list[str] | None = None) -> None:
        self.modified_messages.append((message_id, add_label_ids, remove_label_ids))


def _serialize_results(
    *,
    live_requested: bool,
    live_runtime: bool,
    settings: Settings,
    label_id: str,
    ensure_result: Any,
    backfill_results: list[Any],
    archive_future: bool,
    archive_existing: bool,
    apply_existing: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "live_requested": live_requested,
        "live_runtime": live_runtime,
        "label": settings.gmail_label,
        "label_id": label_id,
        "archive_future": archive_future,
        "archive_existing": archive_existing,
        "apply_existing": apply_existing,
        "future_filters": asdict(ensure_result),
        "existing_filters": [asdict(result) for result in backfill_results],
    }
    payload["planned"] = {
        "future_filters_to_create": list(ensure_result.missing),
        "existing_messages_to_modify": sum(len(result.matched_message_ids) for result in backfill_results),
    }
    payload["applied"] = {
        "future_filters_created": list(ensure_result.created),
        "existing_message_ids_modified": [
            message_id
            for result in backfill_results
            for message_id in result.modified_message_ids
        ],
    }
    return payload


def _run(
    client: GmailClient,
    settings: Settings,
    *,
    live_requested: bool,
    apply_existing: bool,
    archive_future: bool,
    archive_existing: bool,
    dry_run: bool,
) -> dict[str, Any]:
    label_id = ensure_transaction_label(client, settings)
    effective_settings = replace(settings, gmail_label_id=label_id)
    ensure_result = ensure_transaction_filters(
        client,
        effective_settings,
        archive=archive_future,
        dry_run=dry_run,
    )
    backfill_results: list[Any] = []
    if apply_existing:
        backfill_results = apply_existing_filter_rules(
            client,
            effective_settings,
            archive=archive_existing,
            dry_run=dry_run,
        )
    return _serialize_results(
        live_requested=live_requested,
        live_runtime=not dry_run,
        settings=effective_settings,
        label_id=label_id,
        ensure_result=ensure_result,
        backfill_results=backfill_results,
        archive_future=archive_future,
        archive_existing=archive_existing,
        apply_existing=apply_existing,
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ensure Gmail transaction filters and optionally backfill existing messages")
    parser.add_argument("--live", action="store_true", help="Apply filter and backfill changes to Gmail")
    parser.add_argument("--apply-existing", action="store_true", help="Apply the configured rules to already-received messages")
    parser.add_argument("--archive-future", action="store_true", help="Archive future messages that match newly created filters")
    parser.add_argument("--archive-existing", action="store_true", help="Archive already-received messages when backfilling existing rules")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    credentials = google_oauth_credentials() if args.live else None
    live_runtime = bool(args.live and credentials is not None)
    client: GmailClient
    if live_runtime:
        client = build_gmail_client(credentials)
    else:
        client = _DryRunGmailClient(settings.gmail_label_id)

    summary = _run(
        client,
        settings,
        live_requested=args.live,
        apply_existing=args.apply_existing,
        archive_future=args.archive_future,
        archive_existing=args.archive_existing,
        dry_run=not live_runtime,
    )
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
