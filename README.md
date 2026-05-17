# Finance Gmail Tracker

Python service for parsing Gmail bank transaction emails and syncing canonical transaction rows to Google Sheets.

Implemented providers:
- MACHBANK
- Tenpo
- Global66

The default local production path is a labeled-mail sync worker. Pub/Sub push and webhook support remain available as an optional mode, but the containerized runtime does not require a public webhook.

## Local Production Runtime

1. Copy `.env.example` to `.env` and set live values.
2. Bootstrap the sheet and Gmail label.
3. Start the worker container.
4. Optionally enable Pub/Sub push/webhook mode if you have a public callback path.

### Bootstrap

`finance-bootstrap` verifies the live Google auth, ensures the Gmail label exists, and creates the sheet tabs if needed.

### Sync

`finance-sync` performs a one-shot labeled-mail sync against Gmail and writes to the live sheet.

### Worker

`finance-worker-loop` is the long-lived background service. In local sync mode, it scans messages with the configured Gmail label and processes unseen mail directly.

When a new canonical transaction row is inserted, the worker writes a durable Telegram notification event to a local JSONL queue. Updates and deduped rows do not enqueue notifications.

When deterministic parsing fails with `ParseError`, the worker writes a durable parse-failure event to a separate local JSONL queue under `data/` by default. That queue can be drained later to spawn Hermes for parser repairs without changing the normal success path.

### Telegram Notifications

`finance-drain-telegram-notifications` drains queued transaction notification events and prints Telegram-ready messages to stdout. It prints nothing when there is nothing to send.

`finance-drain-parse-failures` drains queued parse-failure events and spawns Hermes once per failure event from the repository workdir.

### Optional Push Mode

If you have a valid Pub/Sub setup and callback endpoint, `finance-renew-watch` starts Gmail watch notifications and `finance-webhook` accepts push notifications.

## Setup

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
```

For live Google access:

```bash
pip install -e '.[google,web]'
```

## Environment Variables

Secrets and deployment settings are read from env vars only.

- `FINANCE_SHEET_ID`
- `FINANCE_GMAIL_LABEL`, defaults to `transactions`
- `FINANCE_GMAIL_LABEL_ID`
- `FINANCE_PUBSUB_TOPIC`
- `FINANCE_WEBHOOK_SECRET`
- `FINANCE_STATE_PATH`, defaults to `./data/state.json`
- `FINANCE_QUEUE_PATH`, defaults to `./data/queue.jsonl`
- `FINANCE_NOTIFICATION_QUEUE_PATH`, defaults to `./data/telegram_notifications.jsonl`
- `FINANCE_PARSE_FAILURE_QUEUE_PATH`, defaults to `./data/parse_failures.jsonl`
- `FINANCE_SPREADSHEET_URL`, optional override; defaults to `https://docs.google.com/spreadsheets/d/<FINANCE_SHEET_ID>/edit`
- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`
- `GOOGLE_OAUTH_TOKEN`
- `GOOGLE_OAUTH_TOKEN_JSON`, accepted for backward compatibility

Required Google OAuth scopes for live mode:

- Gmail read/modify/watch: `https://www.googleapis.com/auth/gmail.modify`
- Google Sheets append/update: `https://www.googleapis.com/auth/spreadsheets`

## Commands

- `finance-bootstrap`
- `finance-sync`
- `finance-worker-loop --once`
- `finance-worker-loop --poll-interval-seconds 30`
- `finance-process-queue`
- `finance-drain-telegram-notifications`
- `finance-drain-parse-failures`
- `finance-renew-watch --dry-run`
- `finance-webhook --host 127.0.0.1 --port 8080`
- `finance-backfill ./fixtures --sender 'Tenpo <no-reply@tenpo.cl>' --subject Compra --out ./out`

## Docker

The local background runtime is containerized.

```bash
docker compose up -d worker
docker compose logs -f worker
```

To enable the optional webhook service:

```bash
docker compose --profile pubsub up -d webhook
```

## Gmail Labeling

The label used for live processing defaults to `transactions`.

- `ensure_transaction_label(client, settings)` returns the configured label ID or creates/finds the label.
- `label_matching_messages(client, settings, query)` applies the label to matching Gmail messages.
- `apply_transaction_label(client, message_id, label_id)` wraps Gmail `users.messages.modify`.

## Recovery

If sync stops or Gmail history becomes invalid:

1. Stop the worker.
2. Back up or delete `data/state.json`.
3. Run `finance-bootstrap`.
4. Run `finance-sync` once.
5. Restart `finance-worker-loop` or `docker compose up -d worker`.

If a queue batch is interrupted, the worker keeps it in `data/queue.jsonl.processing` and reuses it on the next run. Do not delete that file unless you intentionally want to drop the in-flight notifications.

Telegram notification batches use `data/telegram_notifications.jsonl.processing` while they are being drained.

Parse-failure batches use `data/parse_failures.jsonl.processing` while Hermes is being spawned. If a drain is interrupted, rerun `finance-drain-parse-failures`.

The sheet tabs are created automatically when the Google Sheets writer is initialized:
- `RawEmails`
- `Transactions`
- `EmailTransactionLinks`

## Safety

- Never commit Google OAuth secrets, refresh tokens, webhook secrets, or spreadsheet credentials.
- Use env vars only.
- Keep `FINANCE_WEBHOOK_SECRET` private.
- Pub/Sub delivery is at-least-once, so duplicate notifications must be harmless.
- When Google config is missing, commands should stay in dry-run or no-op mode instead of calling Google APIs.
