from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.state import JsonlQueue


def _build_prompt(event: dict[str, object], settings: Settings, repo_root: Path) -> str:
    context = {
        "repo_root": str(repo_root),
        "sheet_id": settings.sheet_id,
        "spreadsheet_url": settings.spreadsheet_url,
        "gmail_label": settings.gmail_label,
        "gmail_label_id": settings.gmail_label_id,
        "state_path": str(settings.state_path),
        "queue_path": str(settings.queue_path),
        "notification_queue_path": str(settings.notification_queue_path),
        "parse_failure_queue_path": str(settings.parse_failure_queue_path),
        "pubsub_topic": settings.pubsub_topic,
    }
    return (
        "You are repairing a deterministic parser failure for the Finance Gmail tracker.\n\n"
        f"Repository workdir: {repo_root}\n"
        "Use Codex gpt-5.4-mini for any code changes or plan execution.\n\n"
        "Your job:\n"
        "1. Inspect the failed email pattern in the event payload.\n"
        "2. Update the parser and tests for the new pattern.\n"
        "3. Rerun the relevant integration or otherwise ensure the resulting data gets filled into the spreadsheet.\n"
        "4. Keep the normal worker path deterministic and avoid adding LLM runtime to success paths.\n\n"
        "Repo context:\n"
        f"{json.dumps(context, indent=2, sort_keys=True)}\n\n"
        "Failed event:\n"
        f"{json.dumps(event, indent=2, sort_keys=True)}\n\n"
        "Constraints:\n"
        "- Keep secrets out of any new code or logs.\n"
        "- Make the smallest change that fixes the parser regression and preserves the current success path.\n"
        "- Run from the repository workdir shown above.\n"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Drain parse-failure events and spawn Hermes for each event")
    parser.parse_args(argv)

    settings = Settings.from_env()
    queue = JsonlQueue(settings.parse_failure_queue_path)
    events, source_path = queue.claim()
    if not events:
        return

    repo_root = Path(__file__).resolve().parents[2]
    for event in events:
        prompt = _build_prompt(event, settings, repo_root)
        subprocess.run(
            [
                "hermes",
                "--yolo",
                "--provider",
                "openai-codex",
                "-m",
                "openai/gpt-5.4-mini",
                "--skills",
                "codex,hermes-agent",
                "-z",
                prompt,
            ],
            cwd=repo_root,
            check=True,
        )

    queue.ack(source_path)
    print(f"processed={len(events)}")


if __name__ == "__main__":
    main()
