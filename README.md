# Finance Gmail Tracker

Automatically parses bank transaction emails from Gmail and logs them to a Google Sheet. A containerized worker polls for new emails every 30 seconds, lists message IDs for the configured Gmail label, fetches full message bodies only for IDs not already in `data/state.json`, extracts transaction data using deterministic parsers, and appends rows to the canonical `Transactions` tab. When a transaction has `transaction_at`, the writer also creates or refreshes an on-demand monthly view tab named `Transactions MM-YYYY` using the spreadsheet locale's formula separator. When a new canonical transaction is inserted, the worker sends a Telegram notification directly. If a parser fails on an unknown email pattern, the failure is queued for later repair (typically via Hermes).

## Supported Banks

- MACHBANK (purchases, incoming/outgoing transfers)
- Tenpo (purchases, transfers)
- Global66 (transactions)

## How It Works

1. Gmail filters label incoming bank emails with `transactions`.
2. The worker container polls the label by message ID and fetches only unseen message bodies.
3. Each email is parsed into a canonical transaction (amount, merchant, date, type).
4. Parsed transactions are deduped and written to three canonical Google Sheets tabs: `RawEmails`, `Transactions`, and `EmailTransactionLinks`.
5. If a transaction has `transaction_at`, the writer creates or refreshes a monthly view tab named `Transactions MM-YYYY`; pt_BR spreadsheets receive semicolon-separated formulas and en_US spreadsheets receive comma-separated formulas.
6. On successful insert, the worker sends a Telegram notification with the spreadsheet link.
7. On parse failure, a repair event is queued; you can run [Hermes](https://github.com/NousResearch/hermes-agent) via `finance-drain-parse-failures` to fix the parser and backfill the failed row.

## Quick Start

```bash
cp .env.example .env   # fill in your values
docker compose up -d worker
docker compose logs -f worker
```

Worker logs include per-iteration timing, label-list counts, unseen-message fetch counts, message ingestion timing, Sheets upsert timing, and Telegram send timing. Use `docker compose logs --timestamps --tail=300 worker` when investigating notification delay.

## Setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev,google]'
pytest
```

## Environment Variables

All config is via env vars. Copy `.env.example` for the full list.

When started with Docker Compose from this repository, the worker reads non-secret integration settings from the repo-local `.env` and Google Workspace OAuth credentials from `/home/nico/.hermes/.env`. Do not copy `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, or `GOOGLE_OAUTH_TOKEN` into this repository. If your shell has an older exported `GOOGLE_OAUTH_TOKEN`, it can override the Hermes-managed value, so clear stale exports before running live Gmail commands.

Note: Google OAuth env vars are required only for live Google mode (writing to the real Sheet / reading from Gmail). If they are missing, commands should stay in dry-run/no-op mode.

| Variable | Required | Default |
|----------|----------|---------|
| `FINANCE_SHEET_ID` | yes | — |
| `GOOGLE_OAUTH_CLIENT_ID` | live only | — |
| `GOOGLE_OAUTH_CLIENT_SECRET` | live only | — |
| `GOOGLE_OAUTH_TOKEN` | live only | — |
| `FINANCE_GMAIL_LABEL` | no | `transactions` |
| `FINANCE_STATE_PATH` | no | `./data/state.json` |
| `FINANCE_QUEUE_PATH` | no | `./data/queue.jsonl` |
| `FINANCE_NOTIFICATION_QUEUE_PATH` | no | `./data/telegram_notifications.jsonl` |
| `FINANCE_PARSE_FAILURE_QUEUE_PATH` | no | `./data/parse_failures.jsonl` |
| `FINANCE_SPREADSHEET_URL` | no | derived from sheet ID |
| `FINANCE_MAX_MESSAGES_PER_ITERATION` | no | `20` |
| `FINANCE_SHEETS_RETRY_BUDGET_SECONDS` | no | `60` |
| `TELEGRAM_BOT_TOKEN` / `FINANCE_TELEGRAM_BOT_TOKEN` | no | — |
| `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID` | no | — |

Required OAuth scopes: `gmail.modify`, `gmail.settings.basic`, `spreadsheets`.

## Commands

| Command | Purpose |
|---------|---------|
| `finance-bootstrap` | Create Gmail label and Sheet tabs |
| `finance-ensure-gmail-filters` | Dry-run Gmail filter plan by default; use `--live` to create filters and optionally backfill existing mail |
| `finance-sync` | One-shot sync of labeled emails |
| `finance-worker-loop --poll-interval-seconds 30` | Long-lived polling worker |
| `finance-drain-telegram-notifications` | Manual fallback for queued Telegram notifications |
| `finance-drain-parse-failures` | Spawn Hermes to fix each failed parse |
| `finance-backfill ./fixtures ...` | Replay fixture files for testing |

## Operations

CRITICAL: before any `git commit`, update this `README.md` and `AGENTS.md` in the same commit so they reflect the current runtime behavior, environment variables, cron jobs or lack of cron jobs, and operational commands.

## Recovery

1. Stop the worker.
2. Back up or delete `data/state.json`.
3. Run `finance-bootstrap`, then `finance-sync` once.
4. Restart with `docker compose up -d worker`.

Interrupted queue batches are kept as `.processing` files and retried automatically.

## Adding a Bank

1. Create `finance_tracker/parsers/<bank>.py`.
2. Register it in `finance_tracker/parsers/__init__.py`.
3. Add fixture emails under `tests/fixtures/` and tests under `tests/`.
4. Run `pytest`.
