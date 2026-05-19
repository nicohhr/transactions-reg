from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.dedupe import DedupeStore
from finance_tracker.google_runtime import build_runtime_clients, google_oauth_credentials, live_runtime_enabled
from finance_tracker.gmail_client import GmailClient
from finance_tracker.models import EmailMessage
from finance_tracker.notifications import TelegramSender, TransactionNotificationQueue, build_telegram_sender
from finance_tracker.sheets import SheetsWriter
from finance_tracker.state import JsonStateStore, JsonlQueue
from finance_tracker.worker import ingest_messages, process_notifications

logger = logging.getLogger(__name__)


def sync_labeled_messages(
    settings: Settings,
    gmail: GmailClient,
    sheets: SheetsWriter,
    state_store: JsonStateStore,
    dedupe: DedupeStore | None = None,
    after: str | None = None,
    before: str | None = None,
    telegram_sender: TelegramSender | None = None,
    notification_queue: TransactionNotificationQueue | None = None,
) -> int:
    dedupe = dedupe or DedupeStore()
    query = f"label:{settings.gmail_label}"
    state = state_store.load()
    started = time.monotonic()
    message_ids = gmail.list_message_ids(query=query, after=after, before=before)
    unseen_message_ids = [message_id for message_id in message_ids if message_id not in state.processed_message_ids]
    message_ids_to_fetch = unseen_message_ids[: settings.max_messages_per_iteration]
    listed_elapsed = time.monotonic() - started
    logger.info(
        "Gmail label poll listed %d messages and %d unseen messages in %.2fs",
        len(message_ids),
        len(unseen_message_ids),
        listed_elapsed,
    )
    messages = sorted((gmail.get_message(message_id) for message_id in message_ids_to_fetch), key=_message_sort_key)
    fetched_elapsed = time.monotonic() - started
    if message_ids_to_fetch:
        logger.info("Gmail label poll fetched %d unseen messages in %.2fs", len(message_ids_to_fetch), fetched_elapsed)
    latest_history_id = _latest_history_id(messages)
    with state_store.transaction() as state:
        processed = ingest_messages(
            messages,
            sheets,
            state,
            dedupe,
            telegram_sender=telegram_sender,
            notification_queue=notification_queue,
            parse_failure_queue_path=settings.parse_failure_queue_path,
            settings=settings,
        )
        if latest_history_id is not None and (
            state.last_history_id is None or _history_id_gt(latest_history_id, state.last_history_id)
        ):
            state.last_history_id = latest_history_id
    logger.info("Gmail label poll processed %d messages in %.2fs", processed, time.monotonic() - started)
    return processed


def run_worker_iteration(
    settings: Settings,
    gmail: GmailClient,
    sheets: SheetsWriter,
    queue: JsonlQueue,
    state_store: JsonStateStore,
    live_enabled: bool,
    telegram_sender: TelegramSender | None = None,
) -> int:
    if not live_enabled:
        logger.info("Worker iteration skipped because live runtime is not enabled")
        return 0

    started = time.monotonic()
    notifications, source_path = queue.claim()
    if notifications:
        logger.info("Processing %d queued Pub/Sub notifications", len(notifications))
    processed = process_notifications(
        notifications,
        gmail,
        sheets,
        state_store,
        telegram_sender=telegram_sender,
        parse_failure_queue_path=settings.parse_failure_queue_path,
        settings=settings,
    )
    queue.ack(source_path)
    if settings.pubsub_topic is None:
        processed += sync_labeled_messages(settings, gmail, sheets, state_store, telegram_sender=telegram_sender)
        notifications, source_path = queue.claim()
        if notifications:
            logger.info("Processing %d queued Pub/Sub notifications after label poll", len(notifications))
        processed += process_notifications(
            notifications,
            gmail,
            sheets,
            state_store,
            telegram_sender=telegram_sender,
            parse_failure_queue_path=settings.parse_failure_queue_path,
            settings=settings,
        )
        queue.ack(source_path)
    logger.info("Worker iteration processed %d messages in %.2fs", processed, time.monotonic() - started)
    return processed


def _latest_history_id(messages: list[EmailMessage]) -> str | None:
    history_ids = [message.gmail_history_id for message in messages if message.gmail_history_id]
    if not history_ids:
        return None
    return max(history_ids, key=_history_id_sort_key)


def _history_id_gt(left: str, right: str) -> bool:
    return _history_id_sort_key(left) > _history_id_sort_key(right)


def _history_id_sort_key(value: str) -> tuple[int, int | str]:
    try:
        return (0, int(value))
    except ValueError:
        return (1, value)


def _message_sort_key(message: EmailMessage) -> tuple[int, int | str, str]:
    history_id = message.gmail_history_id
    history_key = _history_id_sort_key(history_id) if history_id is not None else (1, "")
    received_at = message.received_at.isoformat() if message.received_at else ""
    return (*history_key, received_at)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the long-lived Finance Gmail worker loop")
    parser.add_argument("--dry-run-out", default="./out")
    parser.add_argument("--poll-interval-seconds", type=float, default=30.0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = Settings.from_env()
    queue = JsonlQueue(settings.queue_path)
    credentials = google_oauth_credentials()
    gmail, sheets = build_runtime_clients(settings.sheet_id, Path(args.dry_run_out), credentials)
    state_store = JsonStateStore(settings.state_path)
    live_enabled = live_runtime_enabled(settings.sheet_id, credentials)
    telegram_sender = build_telegram_sender(settings.telegram_bot_token, settings.telegram_chat_id)

    while True:
        processed = run_worker_iteration(
            settings,
            gmail,
            sheets,
            queue,
            state_store,
            live_enabled=live_enabled,
            telegram_sender=telegram_sender,
        )
        if args.once:
            print(f"processed={processed}")
            return
        time.sleep(args.poll_interval_seconds)


if __name__ == "__main__":
    main()
