from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import json
import logging
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from finance_tracker.models import CanonicalTransaction, EmailMessage
from finance_tracker.state import JsonlQueue

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TransactionNotificationQueue:
    path: Path
    spreadsheet_url: str | None

    def enqueue_new_transaction(self, transaction: CanonicalTransaction, message: EmailMessage) -> None:
        JsonlQueue(self.path).enqueue(transaction_notification_event(transaction, message, self.spreadsheet_url))


@dataclass(frozen=True)
class TelegramSender:
    bot_token: str
    chat_id: str
    message_thread_id: int | None = None
    timeout_seconds: float = 10.0

    def send_new_transaction(
        self,
        transaction: CanonicalTransaction,
        message: EmailMessage,
        spreadsheet_url: str | None,
    ) -> None:
        self.send_message(format_telegram_message(transaction_notification_event(transaction, message, spreadsheet_url)))

    def send_message(self, text: str) -> None:
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if self.message_thread_id is not None:
            payload["message_thread_id"] = self.message_thread_id
        request = Request(
            f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                response.read()
        except Exception as exc:  # pragma: no cover - network failures are environment-specific
            logger.warning("Failed to send Telegram notification: %s", exc)


def build_telegram_sender(bot_token: str | None, chat_id: str | None) -> TelegramSender | None:
    if not bot_token or not chat_id:
        logger.info("Telegram notifications disabled: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are not both configured")
        return None
    resolved_chat_id, message_thread_id = _parse_telegram_target(chat_id)
    return TelegramSender(bot_token=bot_token, chat_id=resolved_chat_id, message_thread_id=message_thread_id)


def _parse_telegram_target(target: str) -> tuple[str, int | None]:
    target = target.strip()
    if target.startswith("telegram:"):
        target = target.removeprefix("telegram:")
    if ":" not in target:
        return target, None

    chat_id, thread_id = target.rsplit(":", 1)
    if chat_id and thread_id.isdigit():
        return chat_id, int(thread_id)
    return target, None


def transaction_notification_event(
    transaction: CanonicalTransaction,
    message: EmailMessage,
    spreadsheet_url: str | None,
) -> dict[str, Any]:
    primary = transaction.primary
    return {
        "event_type": "new_transaction",
        "emitted_at": datetime.now(timezone.utc).isoformat(),
        "canonical_id": transaction.canonical_id,
        "gmail_message_id": message.gmail_message_id,
        "provider": str(primary.provider),
        "transaction_type": str(primary.transaction_type),
        "cashflow_effect": str(transaction.cashflow_effect),
        "transaction_at": primary.transaction_at.isoformat() if primary.transaction_at else None,
        "amount": primary.amount,
        "currency": primary.currency,
        "merchant": primary.merchant,
        "counterparty_name": primary.counterparty_name,
        "status": str(primary.status),
        "needs_review": bool(transaction.needs_review or primary.needs_review),
        "spreadsheet_url": spreadsheet_url,
    }


def format_telegram_message(event: dict[str, Any]) -> str:
    party = event.get("merchant") or event.get("counterparty_name") or "Unknown counterparty"
    amount = _format_amount(event.get("amount"), event.get("currency"))
    when = _format_local_date(event.get("transaction_at"))
    review = "\nNeeds review: yes" if event.get("needs_review") else ""
    link = event.get("spreadsheet_url") or ""
    lines = [
        f"New transaction: {escape(str(amount))}",
        f"Where: {escape(str(party))}",
        f"When: {escape(when)}",
        f"Type: {escape(str(event.get('cashflow_effect') or event.get('transaction_type') or 'unknown'))}",
        f"ID: {escape(str(event.get('canonical_id') or 'unknown'))}",
    ]
    if link:
        lines.append(f'Sheet: <a href="{escape(str(link), quote=True)}">Open sheet</a>')
    return "\n".join(lines) + review


def _format_local_date(value: Any) -> str:
    if not value:
        return "unknown time"
    try:
        text = str(value)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return parsed.astimezone().strftime("%d-%m-%Y %H:%M")


def _format_amount(amount: Any, currency: Any) -> str:
    if amount is None or amount == "":
        return f"unknown {currency or ''}".strip()
    return f"{currency or ''} {amount}".strip()
