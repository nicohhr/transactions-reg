from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Iterator, Sequence

from finance_tracker.config import Settings
from finance_tracker.parse_failures import parse_failure_companion_path, parse_failure_event_id
from finance_tracker.state import JsonlQueue

MAX_PROMPT_CHARS = 20_000
MAX_BODY_CHARS = 10_000
MAX_TEXT_FIELD_CHARS = 1_000


def _bounded_text(value: object, limit: int = MAX_TEXT_FIELD_CHARS) -> str | None:
    if value is None:
        return None
    text = str(value)
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return f"{text[:limit]}\n...[truncated {omitted} characters]"


def _positive_int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def _bounded_event(event: dict[str, object]) -> dict[str, object]:
    context = event.get("context")
    safe_context: dict[str, object] = {}
    if isinstance(context, dict):
        for key in ("sheet_id", "spreadsheet_url", "gmail_label", "gmail_label_id"):
            if key in context:
                safe_context[key] = _bounded_text(context[key])

    return {
        "event_id": parse_failure_event_id(event),
        "event_type": event.get("event_type"),
        "emitted_at": event.get("emitted_at"),
        "gmail_message_id": event.get("gmail_message_id"),
        "gmail_thread_id": event.get("gmail_thread_id"),
        "gmail_history_id": event.get("gmail_history_id"),
        "received_at": event.get("received_at"),
        "sender": _bounded_text(event.get("sender")),
        "subject": _bounded_text(event.get("subject")),
        "body": _bounded_text(event.get("body"), MAX_BODY_CHARS),
        "snippet": _bounded_text(event.get("snippet")),
        "label_ids": event.get("label_ids"),
        "parse_error": _bounded_text(event.get("parse_error")),
        "parse_error_type": event.get("parse_error_type"),
        "context": safe_context,
    }


def _build_prompt(event: dict[str, object], settings: Settings, repo_root: Path) -> str:
    event_context = event.get("context")
    if not isinstance(event_context, dict):
        event_context = {}
    context = {
        "repo_root": str(repo_root),
        "sheet_id": event_context.get("sheet_id", settings.sheet_id),
        "spreadsheet_url": event_context.get("spreadsheet_url", settings.spreadsheet_url),
        "gmail_label": event_context.get("gmail_label", settings.gmail_label),
    }
    prompt = (
        "You are repairing a deterministic parser failure for the Finance Gmail tracker.\n\n"
        f"Repository workdir: {repo_root}\n"
        "Inspect the existing dirty working tree first and preserve unrelated or in-progress changes.\n"
        "Delegate parser implementation and test edits to Codex using the preloaded Codex skill as needed.\n\n"
        "Your job:\n"
        "1. Inspect the failed email pattern in the bounded event payload.\n"
        "2. Update the deterministic parser plus focused fixtures/tests for the new pattern.\n"
        "3. Run focused parser/worker tests and the canonical ./.venv/bin/pytest -q suite.\n"
        "4. Validate the original event locally; if a live replay is necessary, limit it to the original Gmail message "
        "and avoid duplicate Telegram notification or synthetic production data.\n"
        "5. Keep LLM calls out of the normal worker success path. Do not commit, push, or alter repair queue files.\n"
        "6. Exit unsuccessfully if the repair or required validation is incomplete; the watcher will retry safely.\n\n"
        "Repo context:\n"
        f"{json.dumps(context, indent=2, sort_keys=True)}\n\n"
        "Bounded failed event:\n"
        f"{json.dumps(_bounded_event(event), indent=2, sort_keys=True, ensure_ascii=False)}\n\n"
        "Constraints:\n"
        "- Keep secrets out of any new code or logs.\n"
        "- Make the smallest change that fixes the parser regression and preserves the current success path.\n"
        "- Run from the repository workdir shown above.\n"
    )
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ValueError(f"repair prompt exceeds {MAX_PROMPT_CHARS} characters")
    return prompt


def _handled_event_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    event_ids: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event_ids.add(parse_failure_event_id(json.loads(line)))
    return event_ids


def _receipt(event: dict[str, object], status: str, **extra: object) -> dict[str, object]:
    receipt: dict[str, object] = {
        "event_id": parse_failure_event_id(event),
        "event_type": "parse_failure_repair",
        "gmail_message_id": event.get("gmail_message_id"),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
    }
    receipt.update(extra)
    return receipt


@contextmanager
def _exclusive_queue_lock(path: Path) -> Iterator[bool]:
    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Drain parse-failure events and spawn Hermes for each event")
    parser.add_argument("--queue-path", type=Path)
    parser.add_argument("--max-events", type=int, default=1)
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=_positive_int_env("FINANCE_PARSE_FAILURE_MAX_ATTEMPTS", 3),
    )
    parser.add_argument("--hermes-bin", default="hermes")
    parser.add_argument("--status", action="store_true", help="Report queue counts without claiming or spawning")
    args = parser.parse_args(argv)
    if args.max_events < 1:
        parser.error("--max-events must be at least 1")
    if args.max_attempts < 1:
        parser.error("--max-attempts must be at least 1")

    settings = Settings.from_env()
    queue_path = args.queue_path or settings.parse_failure_queue_path
    queue = JsonlQueue(queue_path)
    handled_path = parse_failure_companion_path(queue_path, "handled")
    failed_path = parse_failure_companion_path(queue_path, "failed")
    repo_root = Path(__file__).resolve().parents[2]

    if args.status:
        processing_path = queue_path.with_suffix(queue_path.suffix + ".processing")
        print(
            json.dumps(
                {
                    "failed": _line_count(failed_path),
                    "handled": _line_count(handled_path),
                    "processing": _line_count(processing_path),
                    "queued": _line_count(queue_path),
                },
                sort_keys=True,
            )
        )
        return

    with _exclusive_queue_lock(queue_path) as acquired:
        if not acquired:
            print("parse-failure drain already running", file=sys.stderr)
            return

        events, source_path = queue.claim()
        if not events:
            return

        handled_ids = _handled_event_ids(handled_path)
        processed = 0
        failed = False
        while events and processed < args.max_events:
            event = dict(events[0])
            event_id = parse_failure_event_id(event)
            event["event_id"] = event_id
            if event_id in handled_ids:
                events.pop(0)
                queue.replace_claimed(events, source_path)
                continue

            prompt = _build_prompt(event, settings, repo_root)
            command = [
                args.hermes_bin,
                "--yolo",
                "--accept-hooks",
                "--provider",
                "openai-codex",
                "-m",
                "openai/gpt-5.4-mini",
                "--skills",
                "codex,hermes-agent",
                "-z",
                prompt,
            ]
            try:
                subprocess.run(command, cwd=repo_root, check=True)
            except (OSError, subprocess.CalledProcessError) as exc:
                attempts = int(event.get("repair_attempts", 0)) + 1
                event["repair_attempts"] = attempts
                event["last_repair_error"] = _bounded_text(exc)
                event["last_repair_at"] = datetime.now(timezone.utc).isoformat()
                if attempts >= args.max_attempts:
                    failed_event = dict(event)
                    failed_event.update(_receipt(event, "failed", attempts=attempts, error=_bounded_text(exc)))
                    failed_event["event_type"] = event.get("event_type", "parse_failure")
                    JsonlQueue(failed_path).enqueue(failed_event)
                    events.pop(0)
                else:
                    events[0] = event
                queue.replace_claimed(events, source_path)
                print(f"repair failed event_id={event_id} attempt={attempts}/{args.max_attempts}", file=sys.stderr)
                failed = True
                break

            # Write the durable receipt before removing the queue item. If the
            # process dies between these operations, the next drain skips it.
            JsonlQueue(handled_path).enqueue(_receipt(event, "handled"))
            handled_ids.add(event_id)
            events.pop(0)
            queue.replace_claimed(events, source_path)
            processed += 1

        if processed:
            print(f"processed={processed}")
        if failed:
            raise SystemExit(1)


def _line_count(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


if __name__ == "__main__":
    main()
