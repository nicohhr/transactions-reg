from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from finance_tracker.config import Settings
from finance_tracker.gmail_client import GmailClient
from finance_tracker.gmail_labels import ensure_transaction_label


@dataclass(frozen=True)
class GmailFilterRule:
    name: str
    from_addresses: tuple[str, ...]
    subject_terms: tuple[str, ...] = ()


@dataclass(frozen=True)
class GmailFilterEnsureResult:
    existing: tuple[str, ...]
    missing: tuple[str, ...]
    created: tuple[str, ...]
    dry_run: bool


@dataclass(frozen=True)
class GmailBackfillResult:
    rule_name: str
    query: str
    matched_message_ids: tuple[str, ...]
    modified_message_ids: tuple[str, ...]
    dry_run: bool


BUILT_IN_FILTER_RULES: tuple[GmailFilterRule, ...] = (
    GmailFilterRule("tenpo", ("no-reply@tenpo.cl",), ("compra", "transferencia")),
    GmailFilterRule("mach", ("contacto@mail.machbank.cl", "no-reply@mail.machbank.cl"), ("compra", "transferencia")),
    GmailFilterRule("global66", ("no-reply@sender.global66.com",), ("global66", "transferencia", "envio")),
)


def render_filter_query(rule: GmailFilterRule) -> str:
    parts = [_or_query("from", rule.from_addresses)]
    if rule.subject_terms:
        parts.append(_or_query("subject", rule.subject_terms))
    return " ".join(parts)


def ensure_transaction_filters(
    client: GmailClient,
    settings: Settings,
    rules: tuple[GmailFilterRule, ...] = BUILT_IN_FILTER_RULES,
    *,
    archive: bool = False,
    dry_run: bool = True,
) -> GmailFilterEnsureResult:
    label_id = ensure_transaction_label(client, settings)
    existing_filters = client.list_filters()
    existing_names: list[str] = []
    missing_names: list[str] = []
    created_names: list[str] = []

    for rule in rules:
        body = filter_body(rule, label_id, archive=archive)
        if any(_same_filter(body, existing) for existing in existing_filters):
            existing_names.append(rule.name)
            continue
        missing_names.append(rule.name)
        if not dry_run:
            client.create_filter(body)
            created_names.append(rule.name)

    return GmailFilterEnsureResult(tuple(existing_names), tuple(missing_names), tuple(created_names), dry_run)


def apply_existing_filter_rules(
    client: GmailClient,
    settings: Settings,
    rules: tuple[GmailFilterRule, ...] = BUILT_IN_FILTER_RULES,
    *,
    archive: bool = False,
    dry_run: bool = True,
) -> list[GmailBackfillResult]:
    label_id = ensure_transaction_label(client, settings)
    results: list[GmailBackfillResult] = []
    for rule in rules:
        query = render_filter_query(rule)
        message_ids = tuple(client.list_message_ids(query=query))
        modified: list[str] = []
        for message_id in message_ids:
            if not dry_run:
                client.modify_message_labels(message_id, [label_id], remove_label_ids=["INBOX"] if archive else None)
                modified.append(message_id)
        results.append(GmailBackfillResult(rule.name, query, message_ids, tuple(modified), dry_run))
    return results


def filter_body(rule: GmailFilterRule, label_id: str, *, archive: bool = False) -> dict[str, Any]:
    action: dict[str, list[str]] = {"addLabelIds": [label_id]}
    if archive:
        action["removeLabelIds"] = ["INBOX"]
    return {"criteria": {"query": render_filter_query(rule)}, "action": action}


def _or_query(field: str, values: tuple[str, ...]) -> str:
    rendered = " OR ".join(_quote_query_value(value) for value in values)
    return f"{field}:({rendered})"


def _quote_query_value(value: str) -> str:
    if any(char.isspace() for char in value):
        return '"' + value.replace('"', r'\"') + '"'
    return value


def _same_filter(expected: dict[str, Any], existing: dict[str, Any]) -> bool:
    return (existing.get("criteria") or {}) == expected["criteria"] and (existing.get("action") or {}) == expected["action"]
