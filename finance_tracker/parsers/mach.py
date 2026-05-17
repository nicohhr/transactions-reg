from __future__ import annotations

import re

from finance_tracker.models import CashflowEffect, EmailMessage, ParsedTransaction, Provider, TransactionStatus, TransactionType
from finance_tracker.parsers.base import ParseError, amount_to_int, currency_from_amount, field, mask_identifier, parse_datetime


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _between(text: str, start: str, end: str) -> str | None:
    match = re.search(rf"{start}\s+(.+?)\s+{end}", _squash(text), flags=re.I)
    return match.group(1).strip() if match else None


def _regex(text: str, pattern: str) -> str | None:
    match = re.search(pattern, _squash(text), flags=re.I)
    return match.group(1).strip() if match else None


def parse_mach(message: EmailMessage) -> ParsedTransaction:
    subject = message.subject.lower()
    if "compra" in subject:
        return parse_mach_purchase(message)
    if "realizaste una transferencia" in subject:
        return parse_mach_transfer_out(message)
    if "recibiste una transferencia" in subject:
        return parse_mach_transfer_in(message)
    raise ParseError("unknown MACH template")


def parse_mach_purchase(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = (
        field(text, "Monto CLP")
        or _regex(text, r"Monto\s+CLP\s*\$\s*([\d.]+)")
        or _regex(text, r"Monto\s*\(moneda original\)\s*\$\s*([\d.]+\s*[A-Z]{3})")
    )
    if not amount_to_int(amount_raw):
        amount_raw = _regex(text, r"Monto\s+CLP\s*\$\s*([\d.]+)") or _regex(text, r"Monto\s*\(moneda original\)\s*\$\s*([\d.]+\s*[A-Z]{3})")
    original_raw = field(text, "Monto moneda original") or _regex(text, r"Monto\s*\(moneda original\)\s*\$\s*([\d.]+\s*[A-Z]{3})")
    transaction_at = parse_datetime(field(text, "Fecha y hora") or _regex(text, r"Fecha y\s*hora\s*(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(?::\d{2})?)"))
    reference = field(text, "Identificador Visa") or _regex(text, r"Identificador\s+Visa\s*(\d+)")
    merchant = field(text, "Comercio") or _between(text, r"Comercio", r"Monto\s*\(moneda original\)")
    if merchant and " Monto" in merchant:
        merchant = merchant.split(" Monto", 1)[0].strip()
    if not amount_raw or not merchant or not transaction_at:
        raise ParseError("missing MACH purchase fields")
    amount = amount_to_int(amount_raw)
    card_last4 = field(text, "Últimos 4 dígitos", "Ultimos 4 digitos")
    if not card_last4 or not re.fullmatch(r"\d{4}", card_last4):
        card_last4 = _regex(text, r"(?:Últimos|Ultimos)\s+4\s+dígitos(?:\s+de\s+la\s+tarjeta)?\s*(\d{4})")
    return ParsedTransaction(
        provider=Provider.MACH,
        transaction_type=TransactionType.CARD_PURCHASE,
        transaction_at=transaction_at,
        amount=-(amount or 0),
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.EXPENSE,
        status=TransactionStatus.SETTLED,
        original_amount=amount_to_int(original_raw),
        original_currency=currency_from_amount(original_raw),
        merchant=merchant,
        reference_code=reference,
        account_provider="mach",
        instrument_type="debit_card",
        card_last4=card_last4,
        evidence={"amount": amount_raw, "merchant": merchant, "reference": reference or ""},
    )


def parse_mach_transfer_out(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = field(text, "Monto") or _regex(text, r"\bMonto\s*\$\s*([\d.]+)")
    fecha_raw = field(text, "Fecha")
    transaction_at = parse_datetime(fecha_raw) or parse_datetime(_regex(text, r"\bFecha\s*(\d{2}/\d{2}/\d{4}\s*-\s*\d{2}:\d{2}:\d{2})"))
    recipient = field(text, "Nombre destinatario", "Destinatario") or _between(text, r"Nombre\s+destinatario", r"RUT")
    if recipient and " RUT " in _squash(recipient):
        recipient = _squash(recipient).split(" RUT ", 1)[0].strip()
    bank = field(text, "Banco destino", "Banco de destino") or _between(text, r"Banco\s+destino", r"Cuenta\s+destino")
    if bank and " Cuenta destino" in _squash(bank):
        bank = _squash(bank).split(" Cuenta destino", 1)[0].strip()
    if not amount_raw or not transaction_at:
        raise ParseError("missing MACH outgoing transfer fields")
    amount = amount_to_int(amount_raw)
    return ParsedTransaction(
        provider=Provider.MACH,
        transaction_type=TransactionType.OUTGOING_TRANSFER,
        transaction_at=transaction_at,
        amount=-(amount or 0),
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.EXPENSE,
        status=TransactionStatus.SUCCESSFUL,
        counterparty_name=recipient,
        counterparty_rut_masked=mask_identifier(field(text, "RUT") or _between(text, r"RUT", r"Banco\s+destino")),
        counterparty_bank=bank,
        counterparty_account_masked=mask_identifier(field(text, "Cuenta destino", "Nº cuenta de destino", "Numero cuenta de destino") or _between(text, r"Cuenta\s+destino", r"Monto")),
        reference_code=field(text, "Código de confirmación", "Codigo de confirmacion") or _regex(text, r"Código\s+de\s+confirmación\s*(\d+)"),
        message_or_comment=field(text, "Mensaje"),
        account_provider="mach",
        instrument_type="bank_account",
        evidence={"amount": amount_raw, "recipient": recipient or ""},
    )


def parse_mach_transfer_in(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = field(text, "Monto")
    transaction_at = parse_datetime(field(text, "Fecha"))
    sender = field(text, "Nombre remitente", "Nombre originador", "Remitente", "Origen")
    if not amount_raw:
        raise ParseError("missing MACH incoming transfer amount")
    amount = amount_to_int(amount_raw)
    return ParsedTransaction(
        provider=Provider.MACH,
        transaction_type=TransactionType.INCOMING_TRANSFER,
        transaction_at=transaction_at,
        amount=amount,
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.INCOME,
        status=TransactionStatus.SUCCESSFUL,
        counterparty_name=sender,
        counterparty_rut_masked=mask_identifier(field(text, "RUT")),
        counterparty_bank=field(text, "Banco origen", "Banco"),
        reference_code=field(text, "Código de confirmación", "Codigo de confirmacion"),
        message_or_comment=field(text, "Mensaje"),
        account_provider="mach",
        instrument_type="bank_account",
        evidence={"amount": amount_raw, "sender": sender or ""},
    )
