from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class Provider(StrEnum):
    MACH = "mach"
    TENPO = "tenpo"
    GLOBAL66 = "global66"
    UNKNOWN = "unknown"


class TransactionType(StrEnum):
    CARD_PURCHASE = "card_purchase"
    OUTGOING_TRANSFER = "outgoing_transfer"
    INCOMING_TRANSFER = "incoming_transfer"
    REMITTANCE = "remittance"
    UNKNOWN = "unknown"


class CashflowEffect(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"
    INTERNAL_TRANSFER = "internal_transfer"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


class TransactionStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    SUCCESSFUL = "successful"
    SETTLED = "settled"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EmailMessage:
    gmail_message_id: str
    gmail_thread_id: str | None
    gmail_history_id: str | None
    received_at: datetime | None
    sender: str
    subject: str
    body: str
    snippet: str = ""
    label_ids: list[str] = field(default_factory=list)


@dataclass
class ParsedTransaction:
    provider: Provider
    transaction_type: TransactionType
    transaction_at: datetime | None
    amount: int | None
    currency: str
    cashflow_effect: CashflowEffect
    status: TransactionStatus = TransactionStatus.UNKNOWN
    timezone: str = "America/Santiago"
    original_amount: int | float | None = None
    original_currency: str | None = None
    clp_amount: int | None = None
    merchant: str | None = None
    counterparty_name: str | None = None
    counterparty_rut_masked: str | None = None
    counterparty_bank: str | None = None
    counterparty_account_masked: str | None = None
    reference_code: str | None = None
    message_or_comment: str | None = None
    account_provider: str | None = None
    instrument_type: str = "unknown"
    card_last4: str | None = None
    source_message_id: str | None = None
    confidence: str = "high"
    needs_review: bool = False
    evidence: dict[str, str] = field(default_factory=dict)

    def dedupe_key(self) -> str:
        if self.provider == Provider.GLOBAL66 and self.reference_code:
            return f"global66:{self.reference_code}"
        if self.reference_code:
            return f"{self.provider}:{self.transaction_type}:{self.reference_code}"
        timestamp = self.transaction_at.isoformat(timespec="minutes") if self.transaction_at else "unknown_time"
        party = self.merchant or self.counterparty_name or "unknown_party"
        return ":".join(
            [
                str(self.transaction_type),
                timestamp,
                str(abs(self.amount or 0)),
                self.currency,
                normalize_key_text(party),
                self.card_last4 or self.counterparty_account_masked or "",
            ]
        )

    def canonical_id(self) -> str:
        import hashlib

        digest = hashlib.sha256(self.dedupe_key().encode("utf-8")).hexdigest()[:16]
        return f"txn_{digest}"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["provider"] = str(self.provider)
        data["transaction_type"] = str(self.transaction_type)
        data["cashflow_effect"] = str(self.cashflow_effect)
        data["status"] = str(self.status)
        data["transaction_at"] = self.transaction_at.isoformat() if self.transaction_at else None
        data["dedupe_key"] = self.dedupe_key()
        data["canonical_id"] = self.canonical_id()
        return data


@dataclass
class CanonicalTransaction:
    canonical_id: str
    dedupe_key: str
    events: list[ParsedTransaction]
    cashflow_effect: CashflowEffect
    transfer_group_id: str | None = None
    needs_review: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def primary(self) -> ParsedTransaction:
        return self.events[-1]


def normalize_key_text(value: str) -> str:
    return " ".join(value.upper().strip().split())
