from __future__ import annotations

import re
from datetime import datetime
from email.parser import Parser
from email.policy import default
from html import unescape

from finance_tracker.models import EmailMessage, ParsedTransaction, Provider


class ParseError(ValueError):
    pass


def parse_email(message: EmailMessage) -> ParsedTransaction:
    from finance_tracker.parsers.global66 import parse_global66_transaction
    from finance_tracker.parsers.mach import parse_mach
    from finance_tracker.parsers.tenpo import parse_tenpo

    sender_subject = f"{message.sender} {message.subject}".lower()
    if "mach" in sender_subject or "somosmach" in sender_subject:
        parsed = parse_mach(message)
    elif "tenpo" in sender_subject:
        parsed = parse_tenpo(message)
    elif "global66" in sender_subject:
        parsed = parse_global66_transaction(message)
    else:
        raise ParseError("unsupported provider")
    parsed.source_message_id = message.gmail_message_id
    return parsed


def body_from_eml(raw: str) -> str:
    msg = Parser(policy=default).parsestr(raw)
    parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype in {"text/plain", "text/html"}:
                parts.append(str(part.get_content()))
    else:
        parts.append(str(msg.get_content()))
    return clean_text("\n".join(parts))


def clean_text(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    value = unescape(value)
    value = value.replace("\xa0", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s+", "\n", value)
    return value.strip()


def field(text: str, *labels: str) -> str | None:
    label_pattern = "|".join(re.escape(label) for label in labels)
    pattern = rf"(?:{label_pattern})\s*:?\s*([^\n\r]+)"
    match = re.search(pattern, text, flags=re.I)
    if match:
        return match.group(1).strip().strip("-").strip()
    return None


def amount_to_int(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = re.sub(r"[^\d,.-]", "", value)
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").split(",", 1)[0]
    elif "," in cleaned:
        cleaned = cleaned.split(",", 1)[0].replace(".", "")
    else:
        cleaned = cleaned.replace(".", "")
    return int(cleaned)


def parse_datetime(date_value: str | None, time_value: str | None = None) -> datetime | None:
    if not date_value:
        return None
    candidate = f"{date_value} {time_value}" if time_value else date_value
    candidate = candidate.strip()
    for fmt in ("%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y - %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y"):
        try:
            return datetime.strptime(candidate, fmt)
        except ValueError:
            continue
    return None


def mask_identifier(value: str | None, visible: int = 4) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", value)
    if not digits:
        return value.strip()
    if len(digits) <= visible:
        return "*" * len(digits)
    return f"{'*' * (len(digits) - visible)}{digits[-visible:]}"


def currency_from_amount(value: str | None, default: str = "CLP") -> str:
    if not value:
        return default
    match = re.search(r"\b([A-Z]{3})\b", value)
    return match.group(1) if match else default


def provider_from_sender(sender: str) -> Provider:
    lowered = sender.lower()
    if "mach" in lowered or "somosmach" in lowered:
        return Provider.MACH
    if "tenpo" in lowered:
        return Provider.TENPO
    if "global66" in lowered:
        return Provider.GLOBAL66
    return Provider.UNKNOWN
