from finance_tracker.models import CashflowEffect, EmailMessage, Provider, TransactionType
from finance_tracker.parsers import parse_email

from tests.conftest import fixture_text


def test_mach_purchase_extracts_expected_fields() -> None:
    message = EmailMessage("mach-purchase-1", None, None, None, "MACHBANK <contacto@mail.machbank.cl>", "Tu compra con MACHBANK", fixture_text("mach_purchase.txt"))

    parsed = parse_email(message)

    assert parsed.provider == Provider.MACH
    assert parsed.transaction_type == TransactionType.CARD_PURCHASE
    assert parsed.cashflow_effect == CashflowEffect.EXPENSE
    assert parsed.merchant == "HORCON DE PIEDRA CARLOS E"
    assert parsed.amount == -2000
    assert parsed.clp_amount == 2000
    assert parsed.card_last4 == "8842"
    assert parsed.transaction_at.isoformat() == "2026-05-16T13:44:00"
    assert parsed.reference_code == "386136602699820"


def test_mach_purchase_extracts_line_wrapped_gmail_body() -> None:
    body = """Comprobante de pago
Detalle
Comercio HORCON DE PIEDRA CARLOS E   Monto
(moneda original) $ 2.000
CLP   Monto CLP $
2.000   Tarjeta Visa
Débito
Últimos 4 dígitos de la tarjeta
8842
Nombre en tarjeta PERSONA EJEMPLO   Fecha y
hora 16-05-2026 13:44    Identificador Visa
386136602699820
"""
    message = EmailMessage("mach-purchase-wrapped", None, None, None, "MACHBANK <contacto@mail.machbank.cl>", "Tu compra con MACHBANK", body)

    parsed = parse_email(message)

    assert parsed.merchant == "HORCON DE PIEDRA CARLOS E"
    assert parsed.amount == -2000
    assert parsed.card_last4 == "8842"
    assert parsed.transaction_at.isoformat() == "2026-05-16T13:44:00"
    assert parsed.reference_code == "386136602699820"


def test_mach_legacy_purchase_extracts_expected_fields() -> None:
    message = EmailMessage("mach-legacy-purchase", None, None, None, "MACH <contacto@mail.machbank.cl>", "Tu compra con MACH", fixture_text("mach_legacy_purchase.txt"))

    parsed = parse_email(message)

    assert parsed.transaction_type == TransactionType.CARD_PURCHASE
    assert parsed.amount == -12577
    assert parsed.merchant == "ENTEL S.A."
    assert parsed.transaction_at.isoformat() == "2026-06-28T14:55:00"
    assert parsed.reference_code == "7b165912-319e-4345-b435-fde011081b8b"
    assert parsed.instrument_type == "debit_card"


def test_mach_credit_card_purchase_extracts_expected_fields() -> None:
    message = EmailMessage(
        "mach-credit-card-purchase",
        None,
        None,
        None,
        "MACHBANK <contacto@mail.machbank.cl>",
        "Has hecho una compra con tu Tarjeta de Crédito MACHBANK",
        fixture_text("mach_credit_card_purchase.txt"),
    )

    parsed = parse_email(message)

    assert parsed.transaction_type == TransactionType.CARD_PURCHASE
    assert parsed.amount == -12990
    assert parsed.merchant == "COPEC ASISTIDO"
    assert parsed.card_last4 == "5086"
    assert parsed.transaction_at.isoformat() == "2026-06-18T21:25:00"
    assert parsed.reference_code == "J91qFz8T"
    assert parsed.instrument_type == "credit_card"


def test_mach_outgoing_transfer_extracts_expected_fields() -> None:
    message = EmailMessage("mach-transfer-1", None, None, None, "MACHBANK <no-reply@mail.machbank.cl>", "Realizaste una transferencia a PERSONA", fixture_text("mach_transfer_out.txt"))

    parsed = parse_email(message)

    assert parsed.transaction_type == TransactionType.OUTGOING_TRANSFER
    assert parsed.amount == -170000
    assert parsed.counterparty_name == "PERSONA EJEMPLO"
    assert parsed.counterparty_bank == "TENPO PREPAGO"
    assert parsed.counterparty_account_masked == "******7890"
    assert parsed.counterparty_rut_masked == "*****6789"
    assert parsed.reference_code == "166110429509"


def test_mach_outgoing_transfer_extracts_line_wrapped_gmail_body() -> None:
    body = """Realizaste una transferencia
Detalle
Fecha    14/05/2026 - 22:00:36      Nombre destinatario
PERSONA EJEMPLO      RUT    12.345.678-9
Banco destino    TENPO PREPAGO      Cuenta destino
1111234567890     Monto   $170.000      Mensaje         Código de
confirmación    166110429509
"""
    message = EmailMessage("mach-transfer-wrapped", None, None, None, "MACHBANK <no-reply@mail.machbank.cl>", "Realizaste una transferencia a PERSONA", body)

    parsed = parse_email(message)

    assert parsed.amount == -170000
    assert parsed.transaction_at.isoformat() == "2026-05-14T22:00:36"
    assert parsed.counterparty_name == "PERSONA EJEMPLO"
    assert parsed.counterparty_bank == "TENPO PREPAGO"
    assert parsed.reference_code == "166110429509"
