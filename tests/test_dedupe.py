from datetime import datetime

from finance_tracker.dedupe import AccountHint, DedupeStore
from finance_tracker.models import EmailMessage, CashflowEffect, TransactionType
from finance_tracker.parsers import parse_email

from tests.conftest import fixture_text


def test_same_gmail_message_processed_twice_is_duplicate_message() -> None:
    store = DedupeStore()
    event = parse_email(EmailMessage("same-id", None, None, None, "Tenpo <no-reply@tenpo.cl>", "Compra", fixture_text("tenpo_purchase.txt")))

    first_decision, first = store.upsert(event)
    second_decision, second = store.upsert(event)

    assert first_decision == "new"
    assert second_decision == "duplicate_message"
    assert first.canonical_id == second.canonical_id
    assert len(store.canonical_by_key) == 1


def test_mach_outgoing_and_tenpo_incoming_own_transfer_are_internal_transfer() -> None:
    store = DedupeStore()
    own_accounts = [AccountHint(provider="tenpo", name="PERSONA EJEMPLO", bank="TENPO PREPAGO"), AccountHint(provider="mach", bank="MACHBANK")]
    mach = parse_email(EmailMessage("mach-out", None, None, None, "MACHBANK <no-reply@mail.machbank.cl>", "Realizaste una transferencia a PERSONA", fixture_text("mach_transfer_out.txt")))
    tenpo = parse_email(EmailMessage("tenpo-in", None, None, None, "Tenpo <no-reply@tenpo.cl>", "Comprobante de transferencia - Tenpo", fixture_text("tenpo_transfer_in.txt")))

    store.upsert(mach, own_accounts=own_accounts)
    decision, canonical = store.upsert(tenpo, own_accounts=own_accounts)

    assert decision == "internal_transfer_leg"
    assert canonical.cashflow_effect == CashflowEffect.INTERNAL_TRANSFER
    assert canonical.transfer_group_id is not None
    assert all(item.cashflow_effect == CashflowEffect.INTERNAL_TRANSFER for item in (mach, tenpo))


def test_similar_amount_different_merchant_is_not_duplicate() -> None:
    store = DedupeStore()
    first = parse_email(EmailMessage("p1", None, None, datetime(2026, 5, 15, 11, 35), "Tenpo <no-reply@tenpo.cl>", "Compra", fixture_text("tenpo_purchase.txt")))
    second_body = fixture_text("tenpo_purchase.txt").replace("AliExpress", "OTHER STORE").replace("P20260515153534413", "P20260515153534499")
    second = parse_email(EmailMessage("p2", None, None, datetime(2026, 5, 15, 11, 35), "Tenpo <no-reply@tenpo.cl>", "Compra", second_body))

    store.upsert(first)
    decision, canonical = store.upsert(second)

    assert decision == "new"
    assert len(store.canonical_by_key) == 2
    assert canonical.primary.transaction_type == TransactionType.CARD_PURCHASE
