from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Iterable

try:
    from googleapiclient.errors import HttpError
except ImportError:  # pragma: no cover - optional dependency
    HttpError = None

from finance_tracker.dedupe import AccountHint, DedupeStore
from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient
from finance_tracker.models import EmailMessage
from finance_tracker.notifications import TelegramSender, TransactionNotificationQueue
from finance_tracker.parse_failures import enqueue_parse_failure
from finance_tracker.parsers import ParseError, parse_email
from finance_tracker.sheets import SheetsWriter
from finance_tracker.state import JsonStateStore, State

logger = logging.getLogger(__name__)


def ingest_messages(
    messages: Iterable[EmailMessage],
    sheets: SheetsWriter,
    state: State,
    dedupe: DedupeStore,
    own_accounts: list[AccountHint] | None = None,
    telegram_sender: TelegramSender | None = None,
    notification_queue: TransactionNotificationQueue | None = None,
    parse_failure_queue_path: Path | None = None,
    settings: Settings | None = None,
) -> int:
    processed = 0
    for message in messages:
        if message.gmail_message_id in state.processed_message_ids:
            continue
        message_started = time.monotonic()
        received_at = message.received_at.isoformat() if message.received_at else "unknown"
        logger.info("Ingesting Gmail message %s received_at=%s", message.gmail_message_id, received_at)
        try:
            sheets.append_raw_email(message, parse_status="pending")
            event = parse_email(message)
            decision, canonical = dedupe.upsert(event, own_accounts=own_accounts)
            sheets_started = time.monotonic()
            inserted = sheets.upsert_transaction(canonical)
            logger.info(
                "Sheets upsert for message %s canonical_id=%s inserted=%s took %.2fs",
                message.gmail_message_id,
                canonical.canonical_id,
                inserted,
                time.monotonic() - sheets_started,
            )
            if inserted:
                if telegram_sender is not None:
                    telegram_started = time.monotonic()
                    telegram_sender.send_new_transaction(canonical, message, settings.spreadsheet_url if settings else None)
                    logger.info(
                        "Telegram notification for message %s canonical_id=%s took %.2fs",
                        message.gmail_message_id,
                        canonical.canonical_id,
                        time.monotonic() - telegram_started,
                    )
                elif notification_queue is not None:
                    notification_queue.enqueue_new_transaction(canonical, message)
            sheets.link_email(message.gmail_message_id, canonical.canonical_id, decision)
            state.processed_message_ids.append(message.gmail_message_id)
            processed += 1
            logger.info("Finished Gmail message %s in %.2fs", message.gmail_message_id, time.monotonic() - message_started)
        except ParseError as exc:
            sheets.append_raw_email(message, parse_status="failed", error=str(exc))
            if parse_failure_queue_path is not None and settings is not None:
                enqueue_parse_failure(parse_failure_queue_path, message, exc, settings)
                # The durable parse-failure queue owns retries. Mark the Gmail
                # message handled only after enqueue succeeds so a queue write
                # error cannot silently discard the repair request.
                state.processed_message_ids.append(message.gmail_message_id)
            logger.info("Parser failed for Gmail message %s: %s", message.gmail_message_id, exc)
        except Exception as exc:
            if _is_sheets_rate_limit(exc):
                logger.warning(
                    "Sheets rate limit while ingesting Gmail message %s; stopping iteration after %d processed",
                    message.gmail_message_id,
                    processed,
                )
                return processed
            sheets.append_raw_email(message, parse_status="failed", error=str(exc))
            raise
    return processed


def process_notifications(
    notifications: list[dict[str, str]],
    gmail: GmailClient,
    sheets: SheetsWriter,
    state_store: JsonStateStore,
    dedupe: DedupeStore | None = None,
    own_accounts: list[AccountHint] | None = None,
    telegram_sender: TelegramSender | None = None,
    notification_queue: TransactionNotificationQueue | None = None,
    parse_failure_queue_path: Path | None = None,
    settings: Settings | None = None,
) -> int:
    dedupe = dedupe or DedupeStore()
    processed = 0
    with state_store.transaction() as state:
        for notification in notifications:
            start_history_id = state.last_history_id or notification.get("historyId")
            if not start_history_id:
                continue
            new_history_id, messages = gmail.history_since(str(start_history_id))
            processed += ingest_messages(
                messages,
                sheets,
                state,
                dedupe,
                own_accounts=own_accounts,
                telegram_sender=telegram_sender,
                notification_queue=notification_queue,
                parse_failure_queue_path=parse_failure_queue_path,
                settings=settings,
            )
            state.last_history_id = new_history_id
    return processed


def _is_sheets_rate_limit(exc: Exception) -> bool:
    if HttpError is not None and isinstance(exc, HttpError):
        return getattr(getattr(exc, "resp", None), "status", None) == 429
    return getattr(getattr(exc, "resp", None), "status", None) == 429
