from __future__ import annotations

from datetime import datetime, timezone

import pytest

from finance_tracker.google_sheets_writer import GoogleSheetsWriter
from finance_tracker.models import CanonicalTransaction, CashflowEffect, EmailMessage, ParsedTransaction, Provider, TransactionType


class Request:
    def __init__(self, response=None, callback=None):
        self.response = response or {}
        self.callback = callback

    def execute(self):
        if self.callback:
            self.callback()
        return self.response


class RetryableResponse:
    def __init__(self, status):
        self.status = status


class RetryableHttpError(Exception):
    def __init__(self, status=429):
        super().__init__(status)
        self.resp = RetryableResponse(status)


class RetryOnceRequest:
    def __init__(self, response=None):
        self.response = response or {"ok": True}
        self.calls = 0

    def execute(self):
        self.calls += 1
        if self.calls == 1:
            raise RetryableHttpError()
        return self.response


class FakeValues:
    def __init__(self, tabs):
        self.tabs = tabs
        self.updates = []
        self.appends = []
        self.get_calls = []

    def get(self, spreadsheetId, range, **kwargs):
        self.get_calls.append((range, kwargs))
        tab = range.split("!", 1)[0]
        if range.endswith("1:1"):
            values = [self.tabs[tab][0]] if self.tabs.get(tab) else []
        else:
            values = self.tabs.get(tab, [])
        return Request({"values": values})

    def update(self, spreadsheetId, range, valueInputOption, body):
        self.updates.append((range, body["values"]))

        def apply():
            tab = range.split("!", 1)[0]
            rows = self.tabs.setdefault(tab, [])
            if range.endswith("A1"):
                if rows:
                    rows[0] = body["values"][0]
                else:
                    rows.append(body["values"][0])
            elif "!" in range:
                row_number = int(range.split("!", 1)[1].split(":", 1)[0][1:])
                while len(rows) < row_number:
                    rows.append([])
                rows[row_number - 1] = body["values"][0]

        return Request(callback=apply)

    def append(self, spreadsheetId, range, valueInputOption, insertDataOption, body):
        self.appends.append((range, body["values"]))

        def apply():
            tab = range.split("!", 1)[0]
            self.tabs.setdefault(tab, []).extend(body["values"])

        return Request(callback=apply)


class FakeSheetsService:
    def __init__(self, tabs=None, locale: str = "en_US") -> None:
        self.values_resource = FakeValues(tabs or {})
        self.spreadsheet_tabs = list((tabs or {}).keys())
        self.batch_updates = []
        self.locale = locale
        self.get_calls = []

    def spreadsheets(self):
        return self

    def get(self, spreadsheetId, fields=None):
        self.get_calls.append(fields)
        if fields == "properties.locale":
            return Request({"properties": {"locale": self.locale}})
        return Request({"sheets": [{"properties": {"title": title}} for title in self.spreadsheet_tabs]})

    def batchUpdate(self, spreadsheetId, body):
        self.batch_updates.append(body)

        def apply():
            for request in body["requests"]:
                add_sheet = request.get("addSheet")
                if add_sheet:
                    title = add_sheet["properties"]["title"]
                    if title not in self.spreadsheet_tabs:
                        self.spreadsheet_tabs.append(title)
                        self.values_resource.tabs.setdefault(title, [])

        return Request(callback=apply)

    def values(self):
        return self.values_resource


def transaction(canonical_id: str = "txn_1", merchant: str = "Store") -> CanonicalTransaction:
    parsed = ParsedTransaction(
        provider=Provider.TENPO,
        transaction_type=TransactionType.CARD_PURCHASE,
        transaction_at=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
        amount=1234,
        currency="CLP",
        cashflow_effect=CashflowEffect.EXPENSE,
        merchant=merchant,
        evidence={"line": "value"},
    )
    return CanonicalTransaction(canonical_id=canonical_id, dedupe_key="dedupe-1", events=[parsed], cashflow_effect=CashflowEffect.EXPENSE)


def test_upsert_transaction_updates_existing_row_and_preserves_manual_columns() -> None:
    tabs = {
        "Transactions": [
            ["canonical_id", "merchant", "category", "subcategory", "notes", "amount"],
            ["txn_1", "Old Store", "Food", "Groceries", "manual note", "100"],
        ]
    }
    service = FakeSheetsService(tabs)
    writer = GoogleSheetsWriter("sheet-id", service=service)

    inserted = writer.upsert_transaction(transaction())

    assert inserted is False

    header = tabs["Transactions"][0]
    updated = dict(zip(header, tabs["Transactions"][1]))
    assert updated["canonical_id"] == "txn_1"
    assert updated["merchant"] == "Store"
    assert updated["amount"] == 1234
    assert updated["category"] == "Food"
    assert updated["subcategory"] == "Groceries"
    assert updated["notes"] == "manual note"


def test_execute_request_retries_once_on_429_then_succeeds(monkeypatch) -> None:
    service = FakeSheetsService({"RawEmails": [], "Transactions": [], "EmailTransactionLinks": []})
    writer = GoogleSheetsWriter("sheet-id", service=service)
    request = RetryOnceRequest()
    sleeps = []

    monkeypatch.setattr("finance_tracker.google_sheets_writer.time.sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr("finance_tracker.google_sheets_writer.random.uniform", lambda _a, _b: 0.0)

    result = writer._execute_request(request)

    assert result == {"ok": True}
    assert request.calls == 2
    assert sleeps == [1.0]


def test_upsert_transaction_appends_when_canonical_id_is_new() -> None:
    service = FakeSheetsService({"Transactions": [["canonical_id", "merchant"]]})
    writer = GoogleSheetsWriter("sheet-id", service=service)

    inserted = writer.upsert_transaction(transaction(canonical_id="txn_2", merchant="New Store"))

    assert inserted is True
    assert len(service.values_resource.tabs["Transactions"]) == 2
    assert service.values_resource.tabs["Transactions"][1][0] == "txn_2"


def test_upsert_transaction_creates_monthly_view_on_demand_with_en_us_formula() -> None:
    tabs = {"Transactions": [["canonical_id", "merchant", "transaction_at"]]}
    service = FakeSheetsService(tabs)
    writer = GoogleSheetsWriter("sheet-id", service=service)

    inserted = writer.upsert_transaction(transaction())

    assert inserted is True
    assert service.spreadsheet_tabs.count("Transactions 01-2026") == 1
    assert service.values_resource.tabs["Transactions 01-2026"][0][0] == (
        '=IFERROR(FILTER(Transactions!A2:ZZ,'
        'REGEXMATCH(TO_TEXT(INDEX(Transactions!A2:ZZ,,MATCH("transaction_at",Transactions!1:1,0))), "^2026-01-")),'
        '"")'
    )


def test_ensure_monthly_tab_uses_semicolon_formula_for_pt_br_locale() -> None:
    service = FakeSheetsService({"Transactions": [["canonical_id", "merchant", "transaction_at"]]}, locale="pt_BR")
    writer = GoogleSheetsWriter("sheet-id", service=service)

    writer.ensure_monthly_tab(transaction().primary.transaction_at)

    assert service.values_resource.tabs["Transactions 01-2026"][0][0] == (
        '=IFERROR(FILTER(Transactions!A2:ZZ;'
        'REGEXMATCH(TO_TEXT(INDEX(Transactions!A2:ZZ;;MATCH("transaction_at";Transactions!1:1;0))); "^2026-01-"));"")'
    )


def test_ensure_monthly_tab_is_idempotent() -> None:
    service = FakeSheetsService({"Transactions": [["canonical_id", "merchant", "transaction_at"]]})
    writer = GoogleSheetsWriter("sheet-id", service=service)
    transaction_at = transaction().primary.transaction_at

    writer.ensure_monthly_tab(transaction_at)
    writer.ensure_monthly_tab(transaction_at)

    assert service.spreadsheet_tabs.count("Transactions 01-2026") == 1
    assert service.values_resource.tabs["Transactions 01-2026"][0][0].startswith("=IFERROR(FILTER(")

    monthly_updates = [r for (r, _vals) in service.values_resource.updates if r == "Transactions 01-2026!A1"]
    assert len(monthly_updates) == 1


def test_caches_prevent_repeated_get_calls_for_headers_titles_and_locale() -> None:
    service = FakeSheetsService({
        "RawEmails": [],
        "Transactions": [["canonical_id", "merchant", "transaction_at"]],
        "EmailTransactionLinks": [],
    })
    writer = GoogleSheetsWriter("sheet-id", service=service)

    writer.append_raw_email(
        EmailMessage(
            gmail_message_id="msg-1",
            gmail_thread_id="thread-1",
            gmail_history_id="hist-1",
            received_at=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
            sender="sender@example.com",
            subject="subject",
            body="body",
            snippet="snippet",
            label_ids=["transactions"],
        ),
        parse_status="parsed",
    )
    writer.append_raw_email(
        EmailMessage(
            gmail_message_id="msg-2",
            gmail_thread_id="thread-2",
            gmail_history_id="hist-2",
            received_at=datetime(2026, 1, 2, 3, 5, tzinfo=timezone.utc),
            sender="sender@example.com",
            subject="subject",
            body="body",
            snippet="snippet",
            label_ids=["transactions"],
        ),
        parse_status="parsed",
    )

    writer.ensure_monthly_tab(transaction().primary.transaction_at)
    writer.ensure_monthly_tab(transaction().primary.transaction_at)

    assert service.get_calls.count("sheets.properties.title") == 1
    assert service.get_calls.count("properties.locale") == 1
    assert service.values_resource.get_calls.count(("RawEmails!1:1", {})) == 1
    assert service.values_resource.get_calls.count(("Transactions 01-2026!A1", {"valueRenderOption": "FORMULA"})) == 1


def test_init_creates_missing_tabs() -> None:
    service = FakeSheetsService({})

    GoogleSheetsWriter("sheet-id", service=service)

    assert service.batch_updates
    assert service.spreadsheet_tabs == ["RawEmails", "Transactions", "EmailTransactionLinks"]


def test_missing_google_dependency_raises_clear_runtime_error(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "googleapiclient.discovery":
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(RuntimeError, match=r'\[google\]'):
        GoogleSheetsWriter("sheet-id", credentials=object())
