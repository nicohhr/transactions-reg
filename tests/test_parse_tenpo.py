from finance_tracker.models import CashflowEffect, EmailMessage, Provider, TransactionType
from finance_tracker.parsers import parse_email

from tests.conftest import fixture_text


def test_tenpo_purchase_extracts_expected_fields() -> None:
    message = EmailMessage("tenpo-purchase-1", None, None, None, "Tenpo <no-reply@tenpo.cl>", "Compra", fixture_text("tenpo_purchase.txt"))

    parsed = parse_email(message)

    assert parsed.provider == Provider.TENPO
    assert parsed.transaction_type == TransactionType.CARD_PURCHASE
    assert parsed.amount == -57502
    assert parsed.merchant == "AliExpress"
    assert parsed.transaction_at.isoformat() == "2026-05-15T11:35:34"
    assert parsed.reference_code == "P20260515153534413"
    assert parsed.cashflow_effect == CashflowEffect.EXPENSE


def test_tenpo_transfer_extracts_expected_fields() -> None:
    message = EmailMessage("tenpo-transfer-1", None, None, None, "Tenpo <no-reply@tenpo.cl>", "Comprobante de transferencia exitoso - Tenpo", fixture_text("tenpo_transfer_out.txt"))

    parsed = parse_email(message)

    assert parsed.transaction_type == TransactionType.OUTGOING_TRANSFER
    assert parsed.amount == -170000
    assert parsed.counterparty_name == "PERSONA EJEMPLO"
    assert parsed.counterparty_bank == "BANCO DE CHILE/EDWARDS"
    assert parsed.counterparty_account_masked == "****7766"
    assert parsed.message_or_comment == "Comision Arriendo 814"
    assert parsed.reference_code == "000075117276"
