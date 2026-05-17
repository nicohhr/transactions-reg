from __future__ import annotations

from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient
from finance_tracker.gmail_labels import ensure_transaction_label
from finance_tracker.state import JsonStateStore


def renew_watch(client: GmailClient, settings: Settings, state_store: JsonStateStore) -> dict[str, str]:
    if not settings.pubsub_topic:
        raise ValueError("FINANCE_PUBSUB_TOPIC is required to renew Gmail watch")
    label_id = ensure_transaction_label(client, settings)
    response = client.watch(label_id, settings.pubsub_topic)
    with state_store.transaction() as state:
        state.last_history_id = response.get("historyId", state.last_history_id)
        state.watch_expiration = response.get("expiration", state.watch_expiration)
    return response
