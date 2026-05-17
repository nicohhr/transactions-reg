from __future__ import annotations

from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient


def ensure_transaction_label(client: GmailClient, settings: Settings) -> str:
    """Return the Gmail label id for the configured transaction label, creating it if needed."""
    if settings.gmail_label_id:
        return settings.gmail_label_id
    return client.get_or_create_label(settings.gmail_label)


def apply_transaction_label(client: GmailClient, message_id: str, label_id: str) -> None:
    client.modify_message_labels(message_id, add_label_ids=[label_id])


def label_matching_messages(client: GmailClient, settings: Settings, query: str) -> int:
    label_id = ensure_transaction_label(client, settings)
    count = 0
    for message in client.list_messages(query=query):
        apply_transaction_label(client, message.gmail_message_id, label_id)
        count += 1
    return count
