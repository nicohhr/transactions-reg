from __future__ import annotations

import base64

import pytest

from finance_tracker.google_gmail_client import GoogleGmailClient


def encoded(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


class Request:
    def __init__(self, response):
        self.response = response

    def execute(self):
        return self.response


class FakeGmailService:
    def __init__(self) -> None:
        self.message_list_calls = []
        self.history_calls = []
        self.watch_calls = []
        self.modify_calls = []
        self.created_labels = []
        self.created_filters = []
        self.filters_response = {"filter": []}
        self.labels_response = {"labels": []}
        self.resource = None
        self.messages_by_id = {
            "msg-1": self.message("msg-1", "Hello"),
            "msg-2": self.message("msg-2", "Second"),
        }

    def users(self):
        return self

    def messages(self):
        self.resource = "messages"
        return self

    def history(self):
        self.resource = "history"
        return self

    def labels(self):
        self.resource = "labels"
        return self

    def settings(self):
        return self

    def filters(self):
        self.resource = "filters"
        return self

    def list(self, **kwargs):
        if self.resource == "history" or "startHistoryId" in kwargs:
            self.history_calls.append(kwargs)
            return Request({"historyId": "12", "history": [{"messagesAdded": [{"message": {"id": "msg-2"}}]}]})
        if self.resource == "filters":
            return Request(self.filters_response)
        if self.resource == "labels":
            return Request(self.labels_response)
        self.message_list_calls.append(kwargs)
        return Request({"messages": [{"id": "msg-1"}]})

    def get(self, **kwargs):
        return Request(self.messages_by_id[kwargs["id"]])

    def watch(self, **kwargs):
        self.watch_calls.append(kwargs)
        return Request({"historyId": "10", "expiration": "1770000000000"})

    def modify(self, **kwargs):
        self.modify_calls.append(kwargs)
        return Request({})

    def create(self, **kwargs):
        if "criteria" in kwargs.get("body", {}):
            self.created_filters.append(kwargs)
            return Request({"id": "filter-1", **kwargs["body"]})
        self.created_labels.append(kwargs)
        return Request({"id": "Label_transactions"})

    def message(self, message_id: str, body: str) -> dict:
        return {
            "id": message_id,
            "threadId": "thread-1",
            "historyId": "7",
            "internalDate": "1710000000000",
            "labelIds": ["INBOX", "transactions"],
            "snippet": body,
            "payload": {
                "headers": [{"name": "From", "value": "bank@example.com"}, {"name": "Subject", "value": "Compra"}],
                "mimeType": "multipart/alternative",
                "parts": [{"mimeType": "text/plain", "body": {"data": encoded(body)}}],
            },
        }


def test_list_messages_fetches_full_messages_and_builds_query() -> None:
    service = FakeGmailService()
    client = GoogleGmailClient(service=service)

    messages = client.list_messages(query="from:bank@example.com", after="2026/01/01", before="2026/02/01")

    assert service.message_list_calls[0]["q"] == "from:bank@example.com after:2026/01/01 before:2026/02/01"
    assert messages[0].gmail_message_id == "msg-1"
    assert messages[0].sender == "bank@example.com"
    assert messages[0].subject == "Compra"
    assert messages[0].body == "Hello"
    assert messages[0].label_ids == ["INBOX", "transactions"]


def test_history_since_fetches_added_messages() -> None:
    service = FakeGmailService()
    client = GoogleGmailClient(service=service)

    history_id, messages = client.history_since("9")

    assert history_id == "12"
    assert service.history_calls[0]["historyTypes"] == ["messageAdded"]
    assert [message.gmail_message_id for message in messages] == ["msg-2"]


def test_label_watch_and_modify_calls_gmail_endpoints() -> None:
    service = FakeGmailService()
    client = GoogleGmailClient(service=service)

    label_id = client.get_or_create_label("transactions")
    watch = client.watch(label_id, "projects/project/topics/topic")
    client.modify_message_labels("msg-1", [label_id], remove_label_ids=["INBOX"])

    assert label_id == "Label_transactions"
    assert service.created_labels[0]["body"]["name"] == "transactions"
    assert service.watch_calls[0]["body"] == {"labelIds": ["Label_transactions"], "topicName": "projects/project/topics/topic"}
    assert watch["historyId"] == "10"
    assert service.modify_calls[0]["body"] == {"addLabelIds": ["Label_transactions"], "removeLabelIds": ["INBOX"]}


def test_filters_calls_gmail_settings_endpoints() -> None:
    service = FakeGmailService()
    service.filters_response = {"filter": [{"id": "filter-existing"}]}
    client = GoogleGmailClient(service=service)

    filters = client.list_filters()
    created = client.create_filter({"criteria": {"query": "from:(bank@example.com)"}, "action": {"addLabelIds": ["Label_transactions"]}})

    assert filters == [{"id": "filter-existing"}]
    assert service.created_filters[0]["body"]["criteria"]["query"] == "from:(bank@example.com)"
    assert created["id"] == "filter-1"


def test_missing_google_dependency_raises_clear_runtime_error(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "googleapiclient.discovery":
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(RuntimeError, match=r'\[google\]'):
        GoogleGmailClient(credentials=object())
