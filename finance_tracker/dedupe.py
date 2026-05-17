from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
import hashlib

from finance_tracker.models import CanonicalTransaction, CashflowEffect, ParsedTransaction, TransactionType, normalize_key_text


@dataclass(frozen=True)
class AccountHint:
    provider: str
    name: str | None = None
    bank: str | None = None
    account_masked: str | None = None
    card_last4: str | None = None
    is_own_account: bool = True


@dataclass
class DedupeStore:
    seen_message_ids: set[str] = field(default_factory=set)
    canonical_by_key: dict[str, CanonicalTransaction] = field(default_factory=dict)

    def upsert(self, event: ParsedTransaction, own_accounts: list[AccountHint] | None = None) -> tuple[str, CanonicalTransaction]:
        if event.source_message_id and event.source_message_id in self.seen_message_ids:
            key = event.dedupe_key()
            existing = self.canonical_by_key.get(key)
            if existing:
                return "duplicate_message", existing
        if event.source_message_id:
            self.seen_message_ids.add(event.source_message_id)

        key = event.dedupe_key()
        if key in self.canonical_by_key:
            canonical = self.canonical_by_key[key]
            canonical.events.append(event)
            canonical.updated_at = datetime.now(timezone.utc)
            return "duplicate_or_status_update", canonical

        mirror = find_internal_transfer_match(event, self.canonical_by_key.values(), own_accounts or [])
        if mirror:
            group_id = mirror.transfer_group_id or transfer_group_id(mirror.primary, event)
            mirror.transfer_group_id = group_id
            mirror.cashflow_effect = CashflowEffect.INTERNAL_TRANSFER
            mirror.primary.cashflow_effect = CashflowEffect.INTERNAL_TRANSFER
            event.cashflow_effect = CashflowEffect.INTERNAL_TRANSFER
            canonical = CanonicalTransaction(
                canonical_id=event.canonical_id(),
                dedupe_key=key,
                events=[event],
                cashflow_effect=CashflowEffect.INTERNAL_TRANSFER,
                transfer_group_id=group_id,
                needs_review=False,
            )
            self.canonical_by_key[key] = canonical
            return "internal_transfer_leg", canonical

        canonical = CanonicalTransaction(
            canonical_id=event.canonical_id(),
            dedupe_key=key,
            events=[event],
            cashflow_effect=event.cashflow_effect,
        )
        self.canonical_by_key[key] = canonical
        return "new", canonical


def find_internal_transfer_match(
    event: ParsedTransaction,
    candidates: list[CanonicalTransaction] | object,
    own_accounts: list[AccountHint],
) -> CanonicalTransaction | None:
    if event.transaction_type not in {TransactionType.OUTGOING_TRANSFER, TransactionType.INCOMING_TRANSFER}:
        return None
    for candidate in candidates:
        other = candidate.primary
        if other.transaction_type == event.transaction_type:
            continue
        if other.transaction_type not in {TransactionType.OUTGOING_TRANSFER, TransactionType.INCOMING_TRANSFER}:
            continue
        if abs(abs(other.amount or 0) - abs(event.amount or 0)) > 0:
            continue
        if other.currency != event.currency:
            continue
        if other.transaction_at and event.transaction_at and abs(other.transaction_at - event.transaction_at) > timedelta(hours=4):
            continue
        if _looks_own_account(event, own_accounts) or _looks_own_account(other, own_accounts):
            return candidate
    return None


def transfer_group_id(a: ParsedTransaction, b: ParsedTransaction) -> str:
    parts = sorted([a.dedupe_key(), b.dedupe_key()])
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"xfer_{digest}"


def _looks_own_account(event: ParsedTransaction, own_accounts: list[AccountHint]) -> bool:
    name = normalize_key_text(event.counterparty_name or "")
    bank = normalize_key_text(event.counterparty_bank or "")
    account = event.counterparty_account_masked or ""
    for account_hint in own_accounts:
        if not account_hint.is_own_account:
            continue
        if account_hint.name and normalize_key_text(account_hint.name) in name:
            return True
        if account_hint.bank and normalize_key_text(account_hint.bank) in bank:
            return True
        if account_hint.account_masked and account_hint.account_masked == account:
            return True
    return False
