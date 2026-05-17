from __future__ import annotations

import argparse
from typing import Sequence

from finance_tracker.config import Settings
from finance_tracker.notifications import build_telegram_sender, format_telegram_message
from finance_tracker.state import JsonlQueue


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Manual fallback for queued Telegram notifications")
    parser.parse_args(argv)

    settings = Settings.from_env()
    queue = JsonlQueue(settings.notification_queue_path)
    events, source_path = queue.claim()
    if not events:
        return

    telegram_sender = build_telegram_sender(settings.telegram_bot_token, settings.telegram_chat_id)
    if telegram_sender is None:
        print("\n\n".join(format_telegram_message(event) for event in events))
    else:
        for event in events:
            telegram_sender.send_message(format_telegram_message(event))
    queue.ack(source_path)


if __name__ == "__main__":
    main()
