from __future__ import annotations

from dataclasses import asdict
import csv
import json
from pathlib import Path
from typing import Protocol

from finance_tracker.models import CanonicalTransaction, EmailMessage


class SheetsWriter(Protocol):
    def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None: ...

    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool: ...

    def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None: ...


class CsvSheetsWriter:
    """Local dry-run writer with Sheets-like tabs as CSV/JSONL files."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def append_raw_email(self, message: EmailMessage, parse_status: str, error: str | None = None) -> None:
        path = self.directory / "RawEmails.jsonl"
        row = asdict(message)
        row["received_at"] = message.received_at.isoformat() if message.received_at else None
        row["parse_status"] = parse_status
        row["error"] = error
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    def upsert_transaction(self, transaction: CanonicalTransaction) -> bool:
        path = self.directory / "Transactions.csv"
        rows = []
        if path.exists():
            with path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        inserted = all(existing.get("canonical_id") != transaction.canonical_id for existing in rows)
        primary = transaction.primary
        row = primary.to_dict()
        row["canonical_id"] = transaction.canonical_id
        row["dedupe_key"] = transaction.dedupe_key
        row["cashflow_effect"] = str(transaction.cashflow_effect)
        row["transfer_group_id"] = transaction.transfer_group_id or ""
        row["needs_review"] = str(transaction.needs_review or primary.needs_review)
        rows = [existing for existing in rows if existing.get("canonical_id") != transaction.canonical_id]
        rows.append({key: json.dumps(value, sort_keys=True) if isinstance(value, dict) else value for key, value in row.items()})
        with path.open("w", newline="", encoding="utf-8") as handle:
            fieldnames = sorted(rows[0].keys()) if rows else sorted(row.keys())
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return inserted

    def link_email(self, gmail_message_id: str, canonical_id: str, relationship: str) -> None:
        path = self.directory / "EmailTransactionLinks.csv"
        exists = path.exists()
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["gmail_message_id", "canonical_id", "relationship"])
            if not exists:
                writer.writeheader()
            writer.writerow({"gmail_message_id": gmail_message_id, "canonical_id": canonical_id, "relationship": relationship})


from finance_tracker.google_sheets_writer import GoogleSheetsWriter
