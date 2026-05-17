from __future__ import annotations

from finance_tracker.models import CashflowEffect, EmailMessage, ParsedTransaction, Provider, TransactionStatus, TransactionType
from finance_tracker.parsers.base import ParseError, amount_to_int, field, mask_identifier, parse_datetime


def parse_tenpo(message: EmailMessage) -> ParsedTransaction:
    subject = message.subject.lower()
    if subject.strip() == "compra" or "compra" in subject:
        return parse_tenpo_purchase(message)
    if "transferencia" in subject and ("exitoso" in subject or "destinatario" in message.body.lower()):
        return parse_tenpo_transfer_out(message)
    if "transferencia" in subject:
        return parse_tenpo_transfer_in(message)
    raise ParseError("unknown Tenpo template")


def parse_tenpo_purchase(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = field(text, "Monto transacción", "Monto transaccion")
    merchant = field(text, "Comercio")
    transaction_at = parse_datetime(field(text, "Fecha"), field(text, "Hora"))
    if not amount_raw or not merchant or not transaction_at:
        raise ParseError("missing Tenpo purchase fields")
    amount = amount_to_int(amount_raw)
    return ParsedTransaction(
        provider=Provider.TENPO,
        transaction_type=TransactionType.CARD_PURCHASE,
        transaction_at=transaction_at,
        amount=-(amount or 0),
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.EXPENSE,
        status=TransactionStatus.SETTLED,
        merchant=merchant,
        reference_code=field(text, "Código de transacción", "Codigo de transaccion"),
        account_provider="tenpo",
        instrument_type="prepaid_card",
        evidence={"amount": amount_raw, "merchant": merchant},
    )


def parse_tenpo_transfer_out(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = field(text, "Monto transferencia")
    transaction_at = parse_datetime(field(text, "Fecha"), field(text, "Hora"))
    if not amount_raw or not transaction_at:
        raise ParseError("missing Tenpo outgoing transfer fields")
    amount = amount_to_int(amount_raw)
    return ParsedTransaction(
        provider=Provider.TENPO,
        transaction_type=TransactionType.OUTGOING_TRANSFER,
        transaction_at=transaction_at,
        amount=-(amount or 0),
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.EXPENSE,
        status=TransactionStatus.SUCCESSFUL,
        counterparty_name=field(text, "Nombre del destinatario", "Destinatario"),
        counterparty_rut_masked=mask_identifier(field(text, "RUT")),
        counterparty_bank=field(text, "Banco de destino", "Banco destino"),
        counterparty_account_masked=mask_identifier(field(text, "Nº cuenta de destino", "Numero cuenta de destino", "Cuenta de destino")),
        reference_code=field(text, "Código de transferencia", "Codigo de transferencia"),
        message_or_comment=field(text, "Mensaje"),
        account_provider="tenpo",
        instrument_type="wallet",
        evidence={"amount": amount_raw},
    )


def parse_tenpo_transfer_in(message: EmailMessage) -> ParsedTransaction:
    text = message.body
    amount_raw = field(text, "Monto transferencia", "Monto")
    transaction_at = parse_datetime(field(text, "Fecha"), field(text, "Hora"))
    if not amount_raw:
        raise ParseError("missing Tenpo incoming transfer amount")
    amount = amount_to_int(amount_raw)
    return ParsedTransaction(
        provider=Provider.TENPO,
        transaction_type=TransactionType.INCOMING_TRANSFER,
        transaction_at=transaction_at,
        amount=amount,
        currency="CLP",
        clp_amount=amount,
        cashflow_effect=CashflowEffect.INCOME,
        status=TransactionStatus.SUCCESSFUL,
        counterparty_name=field(text, "Nombre del remitente", "Remitente", "Origen"),
        counterparty_rut_masked=mask_identifier(field(text, "RUT")),
        counterparty_bank=field(text, "Banco de origen", "Banco origen"),
        reference_code=field(text, "Código de transferencia", "Codigo de transferencia"),
        message_or_comment=field(text, "Mensaje"),
        account_provider="tenpo",
        instrument_type="wallet",
        evidence={"amount": amount_raw},
    )
