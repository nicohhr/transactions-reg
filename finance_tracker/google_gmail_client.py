from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

from finance_tracker.models import EmailMessage


GOOGLE_EXTRA_MESSAGE = 'Google API libraries are not installed. Install this package with extras "[google]".'


class GoogleGmailClient:
    """Gmail API implementation of the GmailClient protocol."""

    def __init__(
        self,
        credentials: Any | None = None,
        service: Any | None = None,
        service_builder: Callable[..., Any] | None = None,
        user_id: str = "me",
    ) -> None:
        self.user_id = user_id
        self._service = service if service is not None else self._build_service(credentials, service_builder)

    def list_messages(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[EmailMessage]:
        return [self.get_message(message_id) for message_id in self.list_message_ids(query=query, after=after, before=before)]

    def list_message_ids(self, query: str | None = None, after: str | None = None, before: str | None = None) -> list[str]:
        query_parts = [part for part in [query, f"after:{after}" if after else None, f"before:{before}" if before else None] if part]
        gmail_query = " ".join(query_parts) or None
        message_ids: list[str] = []
        page_token: str | None = None

        while True:
            kwargs: dict[str, Any] = {"userId": self.user_id}
            if gmail_query is not None:
                kwargs["q"] = gmail_query
            if page_token is not None:
                kwargs["pageToken"] = page_token
            request = self._users().messages().list(**kwargs)
            response = request.execute()
            for item in response.get("messages", []):
                message_ids.append(item["id"])
            page_token = response.get("nextPageToken")
            if not page_token:
                return message_ids

    def history_since(self, history_id: str) -> tuple[str, list[EmailMessage]]:
        message_ids: list[str] = []
        seen: set[str] = set()
        latest_history_id = history_id
        page_token: str | None = None

        while True:
            kwargs: dict[str, Any] = {"userId": self.user_id, "startHistoryId": history_id, "historyTypes": ["messageAdded"]}
            if page_token is not None:
                kwargs["pageToken"] = page_token
            request = self._users().history().list(**kwargs)
            response = request.execute()
            latest_history_id = response.get("historyId", latest_history_id)
            for history_item in response.get("history", []):
                for added in history_item.get("messagesAdded", []):
                    message_id = (added.get("message") or {}).get("id")
                    if message_id and message_id not in seen:
                        seen.add(message_id)
                        message_ids.append(message_id)
            page_token = response.get("nextPageToken")
            if not page_token:
                break

        return latest_history_id, [self.get_message(message_id) for message_id in message_ids]

    def watch(self, label_id: str, topic: str) -> dict[str, str]:
        body = {"labelIds": [label_id], "topicName": topic}
        return self._users().watch(userId=self.user_id, body=body).execute()

    def get_or_create_label(self, name: str) -> str:
        response = self._users().labels().list(userId=self.user_id).execute()
        for label in response.get("labels", []):
            if label.get("name") == name:
                return label["id"]

        body = {"name": name, "labelListVisibility": "labelShow", "messageListVisibility": "show"}
        created = self._users().labels().create(userId=self.user_id, body=body).execute()
        return created["id"]

    def modify_message_labels(self, message_id: str, add_label_ids: list[str], remove_label_ids: list[str] | None = None) -> None:
        body = {"addLabelIds": add_label_ids}
        if remove_label_ids:
            body["removeLabelIds"] = remove_label_ids
        self._users().messages().modify(userId=self.user_id, id=message_id, body=body).execute()

    def list_filters(self) -> list[dict[str, Any]]:
        response = self._users().settings().filters().list(userId=self.user_id).execute()
        return list(response.get("filter", []))

    def create_filter(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._users().settings().filters().create(userId=self.user_id, body=body).execute()

    def _build_service(self, credentials: Any | None, service_builder: Callable[..., Any] | None) -> Any:
        if service_builder is None:
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise RuntimeError(GOOGLE_EXTRA_MESSAGE) from exc
            service_builder = build
        return service_builder("gmail", "v1", credentials=credentials)

    def _users(self) -> Any:
        return self._service.users()

    def get_message(self, message_id: str) -> EmailMessage:
        payload = self._users().messages().get(userId=self.user_id, id=message_id, format="full").execute()
        return _email_message_from_gmail(payload)


def _email_message_from_gmail(message: dict[str, Any]) -> EmailMessage:
    payload = message.get("payload") or {}
    headers = _headers_by_name(payload)
    received_at = _message_datetime(message, headers)
    return EmailMessage(
        gmail_message_id=message["id"],
        gmail_thread_id=message.get("threadId"),
        gmail_history_id=message.get("historyId"),
        received_at=received_at,
        sender=headers.get("from", ""),
        subject=headers.get("subject", ""),
        body=_extract_body(payload),
        snippet=message.get("snippet", ""),
        label_ids=list(message.get("labelIds") or []),
    )


def _headers_by_name(payload: dict[str, Any]) -> dict[str, str]:
    return {header.get("name", "").lower(): header.get("value", "") for header in payload.get("headers", [])}


def _message_datetime(message: dict[str, Any], headers: dict[str, str]) -> datetime | None:
    internal_date = message.get("internalDate")
    if internal_date:
        return datetime.fromtimestamp(int(internal_date) / 1000, tz=timezone.utc)
    date_header = headers.get("date")
    if not date_header:
        return None
    parsed = parsedate_to_datetime(date_header)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _extract_body(payload: dict[str, Any]) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    _collect_body_parts(payload, plain_parts, html_parts)
    return "\n".join(plain_parts or html_parts)


def _collect_body_parts(payload: dict[str, Any], plain_parts: list[str], html_parts: list[str]) -> None:
    mime_type = payload.get("mimeType", "")
    body_data = (payload.get("body") or {}).get("data")
    if body_data and mime_type in {"text/plain", "text/html"}:
        decoded = base64.urlsafe_b64decode(_pad_base64(body_data)).decode("utf-8", errors="replace")
        if mime_type == "text/plain":
            plain_parts.append(decoded)
        else:
            html_parts.append(decoded)
    for part in payload.get("parts", []) or []:
        _collect_body_parts(part, plain_parts, html_parts)


def _pad_base64(value: str) -> str:
    return value + "=" * (-len(value) % 4)
