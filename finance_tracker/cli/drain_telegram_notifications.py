from __future__ import annotations

import argparse
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.notifications import format_telegram_message
from finance_tracker.state import JsonlQueue


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Drain transaction notification events and print Telegram-ready messages")
    parser.parse_args(argv)

    settings = Settings.from_env()
    queue = JsonlQueue(settings.notification_queue_path)
    events, source_path = queue.claim()
    if not events:
        return

    print("\n\n".join(format_telegram_message(event) for event in events))
    queue.ack(source_path)


if __name__ == "__main__":
    main()
