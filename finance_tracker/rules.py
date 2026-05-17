from __future__ import annotations

from dataclasses import dataclass
import re

from finance_tracker.models import ParsedTransaction


@dataclass(frozen=True)
class Rule:
    match_field: str
    pattern: str
    category: str | None = None
    subcategory: str | None = None
    normalized_merchant: str | None = None


def apply_rules(event: ParsedTransaction, rules: list[Rule]) -> dict[str, str | None]:
    result = {"category": None, "subcategory": None, "normalized_merchant": None}
    for rule in rules:
        value = getattr(event, rule.match_field, None)
        if value and re.search(rule.pattern, str(value), flags=re.I):
            result = {
                "category": rule.category,
                "subcategory": rule.subcategory,
                "normalized_merchant": rule.normalized_merchant,
            }
    return result
