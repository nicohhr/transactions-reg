from __future__ import annotations


def extract_with_agent(*_args: object, **_kwargs: object) -> None:
    """Placeholder for future strict-JSON LLM fallback.

    The production-ready default is deterministic-only so tests never call an LLM
    or external service by accident.
    """

    raise NotImplementedError("LLM fallback is intentionally disabled by default")
