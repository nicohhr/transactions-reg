from __future__ import annotations

import argparse
from pathlib import Path

from finance_tracker.dedupe import DedupeStore
from finance_tracker.models import EmailMessage
from finance_tracker.parsers import parse_email
from finance_tracker.sheets import CsvSheetsWriter


def main() -> None:
    parser = argparse.ArgumentParser(description="Dry-run backfill from local anonymized .txt files")
    parser.add_argument("input_dir", type=Path, help="Directory containing .txt email bodies")
    parser.add_argument("--out", type=Path, default=Path("./out"))
    parser.add_argument("--sender", required=True, help="Sender to apply to all local files")
    parser.add_argument("--subject", required=True, help="Subject to apply to all local files")
    args = parser.parse_args()
    writer = CsvSheetsWriter(args.out)
    dedupe = DedupeStore()
    count = 0
    for path in sorted(args.input_dir.glob("*.txt")):
        message = EmailMessage(path.stem, None, None, None, args.sender, args.subject, path.read_text(encoding="utf-8"))
        writer.append_raw_email(message, "pending")
        event = parse_email(message)
        decision, canonical = dedupe.upsert(event)
        writer.upsert_transaction(canonical)
        writer.link_email(message.gmail_message_id, canonical.canonical_id, decision)
        count += 1
    print(f"processed={count} out={args.out}")


if __name__ == "__main__":
    main()
