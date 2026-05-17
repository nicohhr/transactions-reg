from __future__ import annotations

from pathlib import Path
from typing import Iterable

from finance_tracker.dedupe import AccountHint, DedupeStore
from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient
from finance_tracker.models import EmailMessage
from finance_tracker.notifications import TelegramSender, TransactionNotificationQueue
from finance_tracker.parse_failures import enqueue_parse_failure
from finance_tracker.parsers import ParseError, parse_email
from finance_tracker.sheets import SheetsWriter
from finance_tracker.state import JsonStateStore, State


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
        sheets.append_raw_email(message, parse_status="pending")
        try:
            event = parse_email(message)
            decision, canonical = dedupe.upsert(event, own_accounts=own_accounts)
            inserted = sheets.upsert_transaction(canonical)
            if inserted:
                if telegram_sender is not None:
                    telegram_sender.send_new_transaction(canonical, message, settings.spreadsheet_url if settings else None)
                elif notification_queue is not None:
                    notification_queue.enqueue_new_transaction(canonical, message)
            sheets.link_email(message.gmail_message_id, canonical.canonical_id, decision)
            state.processed_message_ids.append(message.gmail_message_id)
            processed += 1
        except ParseError as exc:
            sheets.append_raw_email(message, parse_status="failed", error=str(exc))
            if parse_failure_queue_path is not None and settings is not None:
                enqueue_parse_failure(parse_failure_queue_path, message, exc, settings)
        except Exception as exc:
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
