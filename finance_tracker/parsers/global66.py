from __future__ import annotations

import re

from finance_tracker.models import CashflowEffect, EmailMessage, ParsedTransaction, Provider, TransactionStatus, TransactionType
from finance_tracker.parsers.base import ParseError, amount_to_int, currency_from_amount, field, mask_identifier


def parse_global66_transaction(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    combined = f"{message.subject}\n{text}"
    number = _transaction_number(combined)
    amount_raw = field(text, "Monto") or _amount_line(combined)
    if not number:
        raise ParseError("missing Global66 transaction number")
    amount = amount_to_int(amount_raw)
    currency = currency_from_amount(amount_raw, "CLP")
    lowered = combined.lower()
    status = TransactionStatus.SUCCESSFUL if "exitosa" in lowered or "realizado" in lowered else TransactionStatus.SENT
    cashflow = CashflowEffect.INCOME if "te ha enviado dinero" in lowered else CashflowEffect.EXPENSE
    signed_amount = amount if cashflow == CashflowEffect.INCOME else -(amount or 0)
    return ParsedTransaction(
        provider=Provider.GLOBAL66,
        transaction_type=TransactionType.REMITTANCE,
        transaction_at=message.received_at,
        amount=signed_amount,
        currency=currency,
        original_amount=amount,
        original_currency=currency,
        clp_amount=amount if currency == "CLP" else None,
        cashflow_effect=cashflow,
        status=status,
        counterparty_name=field(text, "Destinatario", "Remitente"),
        counterparty_rut_masked=mask_identifier(field(text, "RUT destinatario", "RUT")),
        counterparty_bank=field(text, "Banco de destino"),
        counterparty_account_masked=mask_identifier(field(text, "Cuenta de destino")),
        reference_code=number,
        message_or_comment=field(text, "Comentario"),
        account_provider="global66",
        instrument_type="wallet",
        needs_review=currency != "CLP",
        confidence="high" if amount_raw else "medium",
        evidence={"transaction_number": number, "amount": amount_raw or ""},
    )


def _transaction_number(text: str) -> str | None:
    marker = r"(?:n|N)?\s*[.º°]*"
    patterns = [rf"(?:Transacci[oó]n|env[ií]o|transferencia)\s*{marker}\s*(\d{{6,}})", rf"{marker}\s*(\d{{6,}})"]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            return match.group(1)
    return None


def _amount_line(text: str) -> str | None:
    match = re.search(r"(?:\$\s*[\d.]+\s*CLP|[\d.,]+\s*[A-Z]{3})", text)
    return match.group(0) if match else None
