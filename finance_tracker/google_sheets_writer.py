from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
import json
import os
import random
import time
from typing import Any, Callable

from finance_tracker.models import CanonicalTransaction, EmailMessage

try:
    from googleapiclient.errors import HttpError
except ImportError:  # pragma: no cover - optional dependency
    HttpError = None


GOOGLE_EXTRA_MESSAGE = 'Google API libraries are not installed. Install this package with extras "[google]".'
MANUAL_TRANSACTION_COLUMNS = {"category", "subcategory", "notes"}
REQUIRED_TABS = ("RawEmails", "Transactions", "EmailTransactionLinks")
MONTHLY_TAB_PREFIX = "Transactions "
SEMICOLON_FORMULA_LOCALE_PREFIXES = ("pt",)
DEFAULT_RETRY_BUDGET_SECONDS = 60.0
DEFAULT_RETRY_INITIAL_DELAY_SECONDS = 1.0
DEFAULT_RETRY_MAX_DELAY_SECONDS = 8.0


class GoogleSheetsWriter:
    """Sheets API implementation of the SheetsWriter protocol."""

    def __init__(
        self,
        sheet_id: str,
        credentials: Any | None = None,
        service: Any | None = None,
        service_builder: Callable[..., Any] | None = None,
        *,
        retry_budget_seconds: float | None = None,
    ) -> None:
        self.sheet_id = sheet_id
        self._service = service if service is not None else self._build_service(credentials, service_builder)
        self._retry_budget_seconds = _retry_budget_seconds(retry_budget_seconds)
        self._spreadsheet_locale_cache: str | None = None
        self._existing_tab_titles_cache: list[str] | None = None
        self._header_row_cache: dict[str, list[str]] = {}
        self._monthly_formula_cache: dict[str, str] = {}
        self._ensure_tabs()

    def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None:
        row = asdict(message)
        row["received_at"] = _format_value(message.received_at)
        row["parse_status"] = parse_status
        row["error"] = error or ""
        self._append_dict("RawEmails", row)

    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
        row = _transaction_row(transaction)
        values = self._get_values("Transactions!A:ZZ")
        headers = values[0] if values else []

        if not headers:
            headers = list(row)
            self._update_values("Transactions!A1", [headers])
            self._append_values("Transactions!A1", [[row.get(header, "") for header in headers]])
            if transaction.primary.transaction_at is not None:
                self.ensure_monthly_tab(transaction.primary.transaction_at)
            return True

        canonical_index = headers.index("canonical_id") if "canonical_id" in headers else None
        matching_row_number: int | None = None
        existing_row: dict[str, Any] = {}
        if canonical_index is not None:
            for offset, values_row in enumerate(values[1:], start=2):
                if len(values_row) > canonical_index and values_row[canonical_index] == transaction.canonical_id:
                    matching_row_number = offset
                    existing_row = _row_dict(headers, values_row)
                    break

        headers = self._extend_headers("Transactions", headers, row)
        if matching_row_number is None:
            self._append_values("Transactions!A1", [[row.get(header, "") for header in headers]])
            if transaction.primary.transaction_at is not None:
                self.ensure_monthly_tab(transaction.primary.transaction_at)
            return True

        merged = existing_row | row
        for column in MANUAL_TRANSACTION_COLUMNS:
            if column in existing_row:
                merged[column] = existing_row[column]
        end_column = _column_name(len(headers))
        self._update_values(f"Transactions!A{matching_row_number}:{end_column}{matching_row_number}", [[merged.get(header, "") for header in headers]])
        if transaction.primary.transaction_at is not None:
            self.ensure_monthly_tab(transaction.primary.transaction_at)
        return False

    def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:
        self._append_dict(
            "EmailTransactionLinks",
            {"gmail_message_id": gmail_message_id, "canonical_id": canonical_id, "relationship": relationship},
        )

    def ensure_monthly_tab(self, transaction_at: datetime) -> str:
        month_key = _month_key(transaction_at)
        tab_title = f"{MONTHLY_TAB_PREFIX}{month_key}"
        existing_tabs = set(self._existing_tab_titles())
        if tab_title not in existing_tabs:
            body = {"requests": [{"addSheet": {"properties": {"title": tab_title}}}]}
            self._execute_request(self._service.spreadsheets().batchUpdate(spreadsheetId=self.sheet_id, body=body))
            self._mark_tab_created(tab_title)

        separator = _formula_argument_separator(self._spreadsheet_locale())
        desired_formula = _monthly_tab_formula(month_key, separator)
        existing_formula = self._monthly_formula_cache.get(tab_title)
        if existing_formula is None:
            existing = self._get_formula_values(f"{tab_title}!A1")
            existing_formula = existing[0][0] if existing and existing[0] else None
            self._monthly_formula_cache[tab_title] = existing_formula or ""
        if existing_formula != desired_formula:
            self._update_values(f"{tab_title}!A1", [[desired_formula]])
            self._monthly_formula_cache[tab_title] = desired_formula

        return tab_title

    def _build_service(self, credentials: Any | None, service_builder: Callable[..., Any] | None) -> Any:
        if service_builder is None:
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise RuntimeError(GOOGLE_EXTRA_MESSAGE) from exc
            service_builder = build
        return service_builder("sheets", "v4", credentials=credentials)

    def _ensure_tabs(self) -> None:
        existing_tabs = set(self._existing_tab_titles())
        missing_tabs = [tab for tab in REQUIRED_TABS if tab not in existing_tabs]
        if not missing_tabs:
            return
        body = {"requests": [{"addSheet": {"properties": {"title": tab}}} for tab in missing_tabs]}
        self._execute_request(self._service.spreadsheets().batchUpdate(spreadsheetId=self.sheet_id, body=body))
        for tab in missing_tabs:
            self._mark_tab_created(tab)

    def _existing_tab_titles(self) -> list[str]:
        if self._existing_tab_titles_cache is not None:
            return list(self._existing_tab_titles_cache)
        response = self._execute_request(
            self._service.spreadsheets().get(spreadsheetId=self.sheet_id, fields="sheets.properties.title")
        )
        sheets = response.get("sheets", [])
        titles: list[str] = []
        for sheet in sheets:
            properties = sheet.get("properties") or {}
            title = properties.get("title")
            if title:
                titles.append(title)
        self._existing_tab_titles_cache = list(titles)
        return titles

    def _spreadsheet_locale(self) -> str | None:
        if self._spreadsheet_locale_cache is not None:
            return self._spreadsheet_locale_cache
        response = self._execute_request(self._service.spreadsheets().get(spreadsheetId=self.sheet_id, fields="properties.locale"))
        properties = response.get("properties") or {}
        locale = properties.get("locale")
        self._spreadsheet_locale_cache = locale if isinstance(locale, str) else None
        return self._spreadsheet_locale_cache

    def _append_dict(self, tab: str, row: dict[str, Any]) -> None:
        headers = self._get_header_row(tab)
        if not headers:
            headers = list(row)
            self._update_values(f"{tab}!A1", [headers])
            self._header_row_cache[tab] = list(headers)
        else:
            headers = self._extend_headers(tab, headers, row)
        self._append_values(f"{tab}!A1", [[_format_value(row.get(header, "")) for header in headers]])

    def _extend_headers(self, tab: str, headers: list[str], row: dict[str, Any]) -> list[str]:
        return _extend_headers(tab, headers, row, self._update_values, cache_setter=lambda extended: self._set_header_row_cache(tab, extended))

    def _values(self) -> Any:
        return self._service.spreadsheets().values()

    def _get_values(self, range_name: str) -> list[list[Any]]:
        response = self._execute_request(self._values().get(spreadsheetId=self.sheet_id, range=range_name))
        return response.get("values", [])

    def _get_formula_values(self, range_name: str) -> list[list[Any]]:
        response = self._execute_request(self._values().get(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueRenderOption="FORMULA",
        ))
        return response.get("values", [])

    def _append_values(self, range_name: str, values: list[list[Any]]) -> None:
        self._execute_request(self._values().append(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": values},
        ))

    def _update_values(self, range_name: str, values: list[list[Any]]) -> None:
        self._execute_request(self._values().update(
            spreadsheetId=self.sheet_id,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body={"values": values},
        ))

    def _get_header_row(self, tab: str) -> list[str]:
        if tab in self._header_row_cache:
            return list(self._header_row_cache[tab])
        values = self._get_values(f"{tab}!1:1")
        headers = list(values[0]) if values else []
        self._header_row_cache[tab] = list(headers)
        return headers

    def _set_header_row_cache(self, tab: str, headers: list[str]) -> None:
        self._header_row_cache[tab] = list(headers)

    def _mark_tab_created(self, tab: str) -> None:
        if self._existing_tab_titles_cache is None:
            return
        if tab not in self._existing_tab_titles_cache:
            self._existing_tab_titles_cache.append(tab)

    def _execute_request(self, request: Any) -> Any:
        deadline = time.monotonic() + self._retry_budget_seconds
        attempt = 0
        while True:
            try:
                return request.execute()
            except Exception as exc:  # pragma: no cover - exercised via tests
                if not _is_retryable_429(exc):
                    raise
                delay = min(DEFAULT_RETRY_INITIAL_DELAY_SECONDS * (2**attempt), DEFAULT_RETRY_MAX_DELAY_SECONDS)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                sleep_for = min(delay + random.uniform(0, delay), remaining)
                time.sleep(sleep_for)
                attempt += 1


def _transaction_row(transaction: CanonicalTransaction) -> dict[str, Any]:
    primary = transaction.primary
    row = primary.to_dict()
    row["canonical_id"] = transaction.canonical_id
    row["dedupe_key"] = transaction.dedupe_key
    row["cashflow_effect"] = str(transaction.cashflow_effect)
    row["transfer_group_id"] = transaction.transfer_group_id or ""
    row["needs_review"] = str(transaction.needs_review or primary.needs_review)
    row["created_at"] = _format_value(transaction.created_at)
    row["updated_at"] = _format_value(transaction.updated_at)
    return {key: _format_value(value) for key, value in row.items()}


def _format_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True)
    if isinstance(value, (list, tuple)):
        return json.dumps(value, sort_keys=True)
    return str(value) if isinstance(value, bool) else value


def _row_dict(headers: list[str], values_row: list[Any]) -> dict[str, Any]:
    return {header: values_row[index] if index < len(values_row) else "" for index, header in enumerate(headers)}


def _extend_headers(
    tab: str,
    headers: list[str],
    row: dict[str, Any],
    update_values: Callable[[str, list[list[Any]]], None] | None = None,
    cache_setter: Callable[[list[str]], None] | None = None,
) -> list[str]:
    missing = [key for key in row if key not in headers]
    if not missing:
        return headers
    extended = headers + missing
    if update_values is not None:
        update_values(f"{tab}!A1", [extended])
    if cache_setter is not None:
        cache_setter(extended)
    return extended


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _month_key(transaction_at: datetime) -> str:
    return transaction_at.strftime("%m-%Y")


def _formula_argument_separator(locale: str | None) -> str:
    normalized = (locale or "").replace("-", "_").lower()
    if any(normalized == prefix or normalized.startswith(f"{prefix}_") for prefix in SEMICOLON_FORMULA_LOCALE_PREFIXES):
        return ";"
    return ","


def _monthly_tab_formula(month_key: str, separator: str = ",") -> str:
    month, year = month_key.split("-")
    iso_prefix = f"{year}-{month}"
    s = separator
    return (
        '=IFERROR('
        'FILTER('
        f'Transactions!A2:ZZ{s}'
        f'REGEXMATCH(TO_TEXT(INDEX(Transactions!A2:ZZ{s}{s}MATCH("transaction_at"{s}Transactions!1:1{s}0))){s} "^{iso_prefix}-")'
        f'){s}'
        '""'
        ')'
    )


def _retry_budget_seconds(value: float | None) -> float:
    if value is not None:
        return float(value)
    raw = os.getenv("FINANCE_SHEETS_RETRY_BUDGET_SECONDS")
    if raw is None or raw == "":
        return DEFAULT_RETRY_BUDGET_SECONDS
    try:
        return float(raw)
    except ValueError:
        return DEFAULT_RETRY_BUDGET_SECONDS


def _is_retryable_429(exc: Exception) -> bool:
    return getattr(getattr(exc, "resp", None), "status", None) == 429
