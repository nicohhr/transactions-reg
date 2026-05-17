from datetime import datetime

from finance_tracker.dedupe import DedupeStore
from finance_tracker.models import EmailMessage, Provider, TransactionType
from finance_tracker.parsers import parse_email

from tests.conftest import fixture_text


def test_global66_extracts_transaction_number_and_amount() -> None:
    message = EmailMessage("g66-1", None, None, datetime(2026, 5, 16, 10, 0), "Global66 <no-reply@sender.global66.com>", "Hemos realizado tu envio n.º 12115084", fixture_text("global66_sent.txt"))

    parsed = parse_email(message)

    assert parsed.provider == Provider.GLOBAL66
    assert parsed.transaction_type == TransactionType.REMITTANCE
    assert parsed.reference_code == "12115084"
    assert parsed.original_amount == 1510
    assert parsed.original_currency == "BRL"
    assert parsed.needs_review is True


def test_global66_multiple_emails_group_to_one_canonical_transaction() -> None:
    store = DedupeStore()
    first = parse_email(EmailMessage("g66-1", None, None, datetime(2026, 5, 16, 10, 0), "Global66 <no-reply@sender.global66.com>", "Hemos realizado tu envio n.º 12115084", fixture_text("global66_sent.txt")))
    second = parse_email(EmailMessage("g66-2", None, None, datetime(2026, 5, 16, 11, 0), "Global66 <no-reply@sender.global66.com>", "Tu transferencia n.° 12115084 ha sido exitosa", fixture_text("global66_success.txt")))

    decision1, canonical1 = store.upsert(first)
    decision2, canonical2 = store.upsert(second)

    assert decision1 == "new"
    assert decision2 == "duplicate_or_status_update"
    assert canonical1.canonical_id == canonical2.canonical_id
    assert len(canonical2.events) == 2
