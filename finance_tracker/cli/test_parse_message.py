from __future__ import annotations

import argparse
import json
from pathlib import Path

from finance_tracker.models import EmailMessage
from finance_tracker.parsers import parse_email


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse one anonymized email body")
    parser.add_argument("path", type=Path)
    parser.add_argument("--sender", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--message-id", default="local-test")
    args = parser.parse_args()
    message = EmailMessage(args.message_id, None, None, None, args.sender, args.subject, args.path.read_text(encoding="utf-8"))
    print(json.dumps(parse_email(message).to_dict(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
