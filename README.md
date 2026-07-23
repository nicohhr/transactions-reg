# Finance Gmail Tracker

Automatically parses bank transaction emails from Gmail and logs them to Google Sheets.
A containerized worker polls the configured Gmail label every 30 seconds, lists message IDs first,
fetches full bodies only for unseen IDs, parses transactions, dedupes them, and writes raw rows
plus canonical transaction rows.

The persistent canonical transaction channel is the `Transactions` tab.
Monthly tabs named `Transactions MM-YYYY` are derived views that are created or refreshed on demand
when a transaction has `transaction_at`. Spreadsheet locale determines the formula argument separator
used for those monthly tabs.

When a new canonical transaction is inserted, the worker sends a Telegram notification directly.
That worker path uses `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID` for the direct Bot API
destination. For topic/thread delivery, set it to `chat_id:thread_id`; this repo's live runtime uses
the same `Transactions` topic target for worker notifications and Hermes background/status messages.
If a parser fails on an unknown email pattern, the worker fsyncs a self-contained repair event before
marking that Gmail message handled. A host cron watcher then drains one event at a time and launches
Hermes from this repository. Hermes background/status messages use `HERMES_TELEGRAM_CHANNEL` /
`FINANCE_HERMES_TELEGRAM_CHANNEL`; the watcher is unrelated to direct worker Telegram delivery.

## Supported Banks

- MACHBANK (purchases, incoming/outgoing transfers)
- Tenpo (purchases, transfers)
- Global66 (transactions)

## How It Works

1. Gmail filters label incoming bank emails with `transactions` by default.
2. The worker polls Gmail for message IDs in that label and fetches only unseen message bodies.
3. Each email is parsed into a canonical transaction shape.
4. Parsed transactions are deduped and written to the canonical Google Sheets tabs:
   - `RawEmails`
   - `Transactions`
   - `EmailTransactionLinks`
5. If a transaction has `transaction_at`, the writer creates or refreshes a monthly view tab named `Transactions MM-YYYY`.
6. Locale-specific formulas use semicolons for `pt_*` spreadsheets and commas otherwise.
7. On successful insert, the worker sends a Telegram notification with the spreadsheet link.
8. On parse failure, a stable-ID repair event is durably queued before the Gmail message is marked handled, so repeated polls do not append duplicate raw rows or repair events.
9. The host watcher claims at most one event per minute, invokes [Hermes](https://github.com/NousResearch/hermes-agent) with a bounded self-contained prompt, and records success in `data/parse_failures.handled.jsonl`. Failed launches remain in `.processing` for retry and move to `data/parse_failures.failed.jsonl` after the configured attempt cap.

## Quick Start

```bash
cp .env.example .env   # fill in your values
docker compose up -d worker
docker compose logs -f worker
```

Worker logs include per-iteration timing, label-list counts, unseen-message fetch counts,
message ingestion timing, Sheets upsert timing, and Telegram send timing.
Use `docker compose logs --timestamps --tail=300 worker` when investigating notification delay.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev,google]'
pytest
```

## Environment Variables

All config is via env vars. Copy `.env.example` for the full list.

When started with Docker Compose from this repository, the worker reads non-secret integration settings
from the repo-local `.env` and Google Workspace OAuth credentials from `/home/nico/.hermes/.env`.
Do not copy Google OAuth secrets into this repository. If your shell has an older exported
`GOOGLE_OAUTH_TOKEN`, it can override the Hermes-managed value, so clear stale exports before running
live Gmail commands.

Dry-run/no-op behavior:

- If `FINANCE_SHEET_ID` or Google OAuth vars are missing, commands avoid Google APIs.
- In that mode, live commands either print a no-op summary or write local dry-run files.

Runtime variables:

- `FINANCE_SHEET_ID`
  - Target Google Sheet ID for live sync.
- `FINANCE_GMAIL_LABEL`
  - Gmail label to sync. Defaults to `transactions`.
- `FINANCE_GMAIL_LABEL_ID`
  - Optional pre-existing label ID. If absent, the label is created or looked up by name.
- `FINANCE_PUBSUB_TOPIC`
  - Optional Pub/Sub topic resource name for Gmail watch notifications.
- `FINANCE_WEBHOOK_SECRET`
  - Shared secret required by the webhook receiver.
- `FINANCE_STATE_PATH`
  - Persistent state file. Defaults to `./data/state.json`.
- `FINANCE_QUEUE_PATH`
  - Durable queue file. Defaults to `./data/queue.jsonl`.
- `FINANCE_NOTIFICATION_QUEUE_PATH`
  - Manual fallback queue file for queued Telegram notifications. Defaults to `./data/telegram_notifications.jsonl`.
- `FINANCE_PARSE_FAILURE_QUEUE_PATH`
  - Durable parse-failure queue file. Defaults to `./data/parse_failures.jsonl`.
- `FINANCE_PARSE_FAILURE_MAX_ATTEMPTS`
  - Maximum Hermes launch attempts before an event moves to `parse_failures.failed.jsonl`.
  - Defaults to `3`.
- `FINANCE_RUNTIME_UID` / `FINANCE_RUNTIME_GID`
  - UID/GID used by Compose worker and webhook processes for writable bind-mounted `data/` files.
  - Both default to `1000` on this deployment.
- `FINANCE_SPREADSHEET_URL`
  - Optional spreadsheet URL override for notification messages.
  - Defaults to `https://docs.google.com/spreadsheets/d/<FINANCE_SHEET_ID>/edit`.
- `FINANCE_MAX_MESSAGES_PER_ITERATION`
  - Caps how many unseen Gmail messages are fully fetched and processed per poll iteration.
  - Defaults to `20`.
- `FINANCE_SHEETS_RETRY_BUDGET_SECONDS`
  - Total retry budget for Sheets API HTTP 429 backoff per operation.
  - Defaults to `60`.
- `TELEGRAM_BOT_TOKEN` / `FINANCE_TELEGRAM_BOT_TOKEN`
  - Telegram bot token used by the worker and the manual fallback drain command.
- `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID`
  - Telegram chat ID used by the worker and the manual fallback drain command for direct Bot API
    notifications.
  - May be either `chat_id` or `chat_id:thread_id` for a persistent Telegram topic.
- `HERMES_TELEGRAM_CHANNEL` / `FINANCE_HERMES_TELEGRAM_CHANNEL`
  - Hermes Telegram target for background/status/repair messages.
  - Accepts friendly values like `Transactions`, `#Transactions`, and `telegram:#Transactions`.
  - For reliable Telegram topic delivery, prefer the exact `chat_id:thread_id` or
    `telegram:chat_id:thread_id` target shown by `hermes send --list telegram`.
- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`
- `GOOGLE_OAUTH_TOKEN`
  - JSON OAuth token payload.
  - `GOOGLE_OAUTH_TOKEN_JSON` is also accepted for backward compatibility.

Required OAuth scopes when running live:

- `gmail.modify`
- `gmail.settings.basic`
- `spreadsheets`

## Commands

- `finance-bootstrap`
  - Create the Gmail label and Sheet tabs.
- `finance-ensure-gmail-filters`
  - Dry-run Gmail filter plan by default.
  - Use `--live` to create filters and optionally backfill existing mail.
- `finance-sync`
  - One-shot sync of labeled emails.
- `finance-worker-loop --poll-interval-seconds 30`
  - Long-lived polling worker.
- `finance-process-queue`
  - Drain queued Pub/Sub notifications.
- `finance-renew-watch`
  - Start or renew Gmail watch notifications.
- `finance-webhook`
  - Receive authenticated Pub/Sub push requests and enqueue them.
- `finance-drain-telegram-notifications`
  - Manual fallback for queued Telegram notifications.
- `finance-drain-parse-failures`
  - Claim and spawn Hermes for one failed parse by default.
  - `--max-events N` bounds work per invocation; `--max-attempts N` overrides the retry cap.
  - `--status` reports active, processing, handled, and failed counts without claiming or spawning.
  - Successful events get durable handled receipts. Launch errors remain safely retryable in
    `parse_failures.jsonl.processing`; exhausted events retain their full payload in
    `parse_failures.failed.jsonl`.
- `finance-backfill ./fixtures ...`
  - Replay fixture files for testing.

## Operations

CRITICAL: before any `git commit`, update this `README.md` and `AGENTS.md` in the same commit so they reflect the current runtime behavior, environment variables, cron jobs or lack of cron jobs, and operational commands.

The deployed host crontab runs the parse-failure watcher every minute:

```cron
* * * * * /home/nico/transactions-reg/scripts/run_parse_failure_watcher.sh >> /home/nico/transactions-reg/.hermes_tmp/parse_failure_watcher.log 2>&1
```

The wrapper uses `flock`, repairs legacy root-owned parse-failure artifacts through a one-shot root
Compose command only when needed, and drains one event. The normal Compose services now run as
`FINANCE_RUNTIME_UID:FINANCE_RUNTIME_GID`, preventing newly created queue files from becoming
root-owned. This cron launches repair agents only; it does not drain Telegram notifications.

Operational checks:

```bash
./.venv/bin/finance-drain-parse-failures --status
crontab -l
tail -100 .hermes_tmp/parse_failure_watcher.log
```

The 14 events that existed before watcher activation are preserved without execution at
`data/parse_failures.pre-watcher-20260723.jsonl`. The updated MACH parser accepts all 14 in local
read-only replay. A later canonical-ID upsert verification found all 14 already present in the
production `Transactions` tab, so it inserted no additional rows and did not send Hermes or
Telegram events.

## Recovery

1. Stop the worker.
2. Back up or delete `data/state.json`.
3. Run `finance-bootstrap`, then `finance-sync` once.
4. Restart with `docker compose up -d worker`.

Interrupted parse-failure work remains in `.processing`; handled receipts prevent a completed event
from launching twice if the process stops between receipt creation and queue cleanup. A launch error
is retried on later watcher runs up to the attempt cap. Inspect `parse_failures.failed.jsonl` and
manually requeue only after resolving the underlying agent/runtime failure.

## Adding a Bank

1. Create `finance_tracker/parsers/<bank>.py`.
2. Register it in `finance_tracker/parsers/__init__.py`.
3. Add fixture emails under `tests/fixtures/` and tests under `tests/`.
4. Run `pytest`.
