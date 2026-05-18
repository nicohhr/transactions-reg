from __future__ import annotations

from typing import Protocol

from finance_tracker.models import EmailMessage


class GmailClient(Protocol):
    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]: ...

    def get_message(self, message_id: str) -> EmailMessage: ...

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]: ...

    def history_since(self, history_id: str) -> tuple[str, list[EmailMessage]]: ...

    def watch(self, label_id: str, topic: str) -> dict[str, str]: ...

    def get_or_create_label(self, name: str) -> str: ...

    def modify_message_labels(self, message_id: str, add_label_ids: list[str]) -> None: ...


class UnconfiguredGmailClient:
    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def get_message(self, message_id: str) -> EmailMessage:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def history_since(self, history_id: str) -> tuple[str, list[EmailMessage]]:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def watch(self, label_id: str, topic: str) -> dict[str, str]:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def get_or_create_label(self, name: str) -> str:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")

    def modify_message_labels(self, message_id: str, add_label_ids: list[str]) -> None:
        raise RuntimeError("Gmail API client is not configured. Inject a production GmailClient implementation.")
