# Finance Gmail Tracker

## CRITICAL: Update documentation before commits

- Before any `git commit` in this repository, update `README.md` and this `AGENTS.md` so they match the current runtime behavior, environment variables, cron jobs or the explicit absence of cron jobs, and the supported operational commands.
- Treat those documentation updates as part of the same commit as the code change they describe.
- Do not commit repo changes until the documentation is current enough that Hermes can understand how the integration works from the repo itself.
- After repo changes, also update Hermes Agent's `transaction-reg` skill when both conditions are true: Hermes Agent is installed on the host machine, and Hermes Agent has a skill that interfaces with this repository's integration.

## Architecture

- The worker is the production path for local use.
- In the default local runtime, the worker polls Gmail for message IDs with the configured label, fetches full message bodies only for IDs not already present in `data/state.json`, parses unseen messages, dedupes them, and writes raw rows plus canonical transaction rows to Google Sheets.
- Canonical writes only go to `Transactions`; monthly tabs named `Transactions MM-YYYY` are on-demand views that are refreshed when a transaction has `transaction_at`, using the spreadsheet locale's formula argument separator.
- Pub/Sub push support is optional. When configured, the webhook only authenticates the push request, decodes the payload, and writes it to `FINANCE_QUEUE_PATH`.
- The queue is durable JSONL on disk. Duplicate or out-of-order notifications must remain harmless.
- Interrupted queue batches are held in `FINANCE_QUEUE_PATH.processing` and retried automatically on the next worker run.
- Telegram notifications for newly inserted canonical transactions are sent directly from the worker via `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID`. The value can be `chat_id` or `chat_id:thread_id`; the live local runtime uses the `Transactions` topic target. The JSONL notification queue and drain command are manual fallback tools only.
- Hermes background/status/repair routing uses `HERMES_TELEGRAM_CHANNEL` / `FINANCE_HERMES_TELEGRAM_CHANNEL`. For the same `Transactions` topic, set this to the same `chat_id:thread_id` target as the worker; friendly `Transactions` values are only fallback normalization for Hermes targets that exist in its channel directory.
- Deterministic parser failures receive stable event IDs, are fsynced to `FINANCE_PARSE_FAILURE_QUEUE_PATH`, and are marked handled in worker state only after enqueue succeeds. This prevents repeated raw-row and repair-event inserts on every poll without losing a failure when the queue cannot be written.
- The host parse-failure watcher runs once per minute, claims at most one event, and spawns Hermes from the repository workdir with a bounded self-contained prompt. Successful launches get durable handled receipts; launch errors stay in `.processing` for retry and move with their full payload to `parse_failures.failed.jsonl` after the attempt cap.
- Google API access is optional. If OAuth env vars are absent, commands stay in dry-run/no-op mode and do not call Google APIs.
- The Gmail label defaults to `transactions`.
- Gmail filter management requires the `gmail.settings.basic` OAuth scope when run live.

## Repo Defaults

- Primary branch: `main` (previously `master`).

## Current Runtime State

- **Mode**: incremental-only (no backfill). The state file was seeded so all currently labeled emails are treated as pre-existing; only future labeled emails are processed.
- **Polling frequency**: 30 seconds (`finance-worker-loop --poll-interval-seconds 30`).
- **Polling API shape**: each label poll lists message IDs first and fetches full Gmail payloads only for unseen IDs, avoiding repeated full-message fetches for already processed mail.
- **Docker Compose env loading**: services load repo-local `.env` for integration settings and `/home/nico/.hermes/.env` for Hermes-managed Google Workspace OAuth credentials. Keep Google OAuth secrets out of the repository.
- **Telegram notifications**: the worker sends new-transaction messages directly when it inserts a new canonical transaction. No scheduled Telegram drain or Telegram-delivery agent is configured.
- **Delay diagnostics**: worker logs include per-iteration elapsed time, label-list counts, unseen-message fetch counts, message ingestion timing, Sheets upsert timing, and Telegram send timing. Use `docker compose logs --timestamps --tail=300 worker` to correlate Gmail receipt, processing, and notification stages.
- **Parse-failure repairs**: host crontab runs `scripts/run_parse_failure_watcher.sh` every minute. It locks against overlapping runs, repairs legacy root ownership if needed, and invokes `finance-drain-parse-failures --max-events 1`. Hermes status/repair routing follows `HERMES_TELEGRAM_CHANNEL`.
- **Historical cutover**: the 14 pre-watcher events are preserved in `data/parse_failures.pre-watcher-20260723.jsonl`. All 14 parse successfully with the updated MACH parser. Canonical-ID upsert verification found all 14 already in live `Transactions`, so no rows were inserted; they were not spawned to Hermes or sent to Telegram.
- **Docker ownership**: Compose runs worker/webhook as `FINANCE_RUNTIME_UID:FINANCE_RUNTIME_GID` (defaults `1000:1000`). The watcher has a narrowly scoped one-shot root ownership repair for legacy parse-failure files.

## Runtime Modes

- Local production sync mode:
- `finance-bootstrap` ensures the Gmail label exists and the canonical Sheets tabs are created.
- `finance-ensure-gmail-filters` plans Gmail filter creation by default; `--live` applies filters and `--apply-existing` backfills existing mail, with `--archive-future` and `--archive-existing` controlling inbox retention.
- `finance-sync` performs a one-shot labeled-mail sync against the live sheet.
- `finance-worker-loop` runs the long-lived local background service.
- `docker compose up -d worker` starts the production-local worker container.
- Optional Pub/Sub mode:
  - `finance-renew-watch` starts or renews Gmail watch notifications for the label and Pub/Sub topic.
  - `finance-webhook` receives authenticated Pub/Sub push requests and enqueues them.
  - `finance-process-queue` drains queued notifications and processes them.
  - `docker compose --profile pubsub up -d webhook` starts the optional webhook container.
- Parser recovery mode:
  - `finance-drain-parse-failures` claims one parser failure by default and spawns Hermes.
  - `--status` is read-only; `--max-events` bounds each invocation; `--max-attempts` overrides the retry cap.
  - `scripts/run_parse_failure_watcher.sh` is the deployed once-per-minute host cron entrypoint.
  - Hermes status/repair routing follows `HERMES_TELEGRAM_CHANNEL`; direct worker transaction
    notifications still use `TELEGRAM_CHAT_ID`.
- Dry-run mode:
  - If Google OAuth vars or `FINANCE_SHEET_ID` are missing, commands avoid Google APIs and either no-op or write to local dry-run files.

## Environment Variables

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
- `TELEGRAM_BOT_TOKEN` / `FINANCE_TELEGRAM_BOT_TOKEN`
  - Telegram bot token used by the worker and the manual fallback drain command.
- `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID`
  - Telegram chat ID used by the worker and the manual fallback drain command for direct Bot API
    notifications.
  - May include a topic/thread suffix as `chat_id:thread_id`.
- `HERMES_TELEGRAM_CHANNEL` / `FINANCE_HERMES_TELEGRAM_CHANNEL`
  - Hermes target for background/status/repair messages.
  - Accepts friendly values like `Transactions`, `#Transactions`, and `telegram:#Transactions`.
  - For reliable topic delivery, prefer the exact `chat_id:thread_id` or
    `telegram:chat_id:thread_id` target shown by `hermes send --list telegram`.
- `FINANCE_PARSE_FAILURE_QUEUE_PATH`
  - Durable parse-failure queue file. Defaults to `./data/parse_failures.jsonl`.
- `FINANCE_PARSE_FAILURE_MAX_ATTEMPTS`
  - Hermes spawn attempts before an event is retained in `parse_failures.failed.jsonl` (default 3).
- `FINANCE_RUNTIME_UID` / `FINANCE_RUNTIME_GID`
  - UID/GID for Compose worker/webhook processes writing bind-mounted `data/` files (defaults 1000/1000).
- `FINANCE_SPREADSHEET_URL`
  - Optional spreadsheet URL override for notification messages. Defaults to `https://docs.google.com/spreadsheets/d/<FINANCE_SHEET_ID>/edit`.
- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`
- `GOOGLE_OAUTH_TOKEN`
  - JSON OAuth token payload. `GOOGLE_OAUTH_TOKEN_JSON` is also accepted for backward compatibility. Docker Compose reads these Google OAuth values from `/home/nico/.hermes/.env`; the repo-local `.env` should contain only non-secret integration settings.
  - If the shell has a stale exported `GOOGLE_OAUTH_TOKEN`, it can override the Hermes-managed file, so clear old exports before running live Gmail commands.
- `FINANCE_MAX_MESSAGES_PER_ITERATION`
  - Caps how many unseen Gmail messages are fully fetched + processed per poll iteration (default 20). This reduces burst load and helps avoid Sheets quota spikes.
- `FINANCE_SHEETS_RETRY_BUDGET_SECONDS`
  - Total retry budget for Sheets API HTTP 429 backoff per operation (default 60 seconds). When exceeded, the worker stops the current iteration gracefully and resumes next poll.

## Testing (Google Sheets quota awareness)

- Unit tests (`pytest`) run against fakes/mocks and do **not** call the real Google APIs.
- Any **live** run that touches Sheets (e.g. `finance-sync`, `finance-worker-loop`, `finance-bootstrap` in live mode) is constrained by the Google Sheets API per-minute quota (commonly **60 read/write requests per minute per user**).
- When validating changes against the real sheet, assume quota is tight and prefer:
  - incremental-only (avoid backfill bursts)
  - small batches via `FINANCE_MAX_MESSAGES_PER_ITERATION`
  - keep `FINANCE_SHEETS_RETRY_BUDGET_SECONDS` in mind (429 backoff may pause an iteration)

## Operations

- Start the local background worker:
  - `docker compose up -d worker`
- Tail logs:
  - `docker compose logs -f worker`
- Stop the local runtime:
  - `docker compose stop`
- Remove containers and network:
  - `docker compose down`
- Run a one-shot live sync:
  - `finance-sync`
- Drain queued Telegram notifications manually:
  - `finance-drain-telegram-notifications`
- Drain parse-failure events and spawn Hermes:
  - `finance-drain-parse-failures`
- Inspect parse-failure queue state without spawning:
  - `./.venv/bin/finance-drain-parse-failures --status`
- Run the same single-event watcher path manually:
  - `scripts/run_parse_failure_watcher.sh`
- Inspect watcher schedule/log:
  - `crontab -l`
  - `tail -100 .hermes_tmp/parse_failure_watcher.log`
- Initialize or repair the live sheet and label:
  - `finance-bootstrap`
- Plan or apply Gmail filters:
  - `finance-ensure-gmail-filters [--live] [--apply-existing] [--archive-future] [--archive-existing]`

## Debugging notification delays (Gmail vs Sheets vs Telegram)

The worker is synchronous per message: it appends RawEmails, parses, upserts to Sheets, and (if inserted) sends Telegram in the same loop.

To diagnose delay for a specific transfer email, use container logs and look for one gmail_message_id across these lines:

- `Ingesting Gmail message <id> received_at=<...>`
- `Sheets upsert for message <id> ... took <Xs>`
- `Telegram notification for message <id> ... took <Xs>`
- `Finished Gmail message <id> in <Xs>`
- `Gmail label poll listed <N> messages and <M> unseen messages in <Xs>`

Command:

```bash
docker logs --since 30m transactions-reg-worker-1 | rg "Ingesting Gmail message|Sheets upsert|Telegram notification|Finished Gmail message|Gmail label poll listed"
```

Interpretation:
- Large gap before `Ingesting Gmail message` -> poll interval / Gmail listing latency.
- Large `Sheets upsert ... took` -> Google Sheets API latency/quota.
- Large `Telegram notification ... took` -> Telegram API/network delay.
- No `Telegram notification ...` for an email -> the transaction was not considered a *new insert* (`inserted=False`) or Telegram env vars are missing.

## Recovery Steps

- If the worker stops processing new mail, check `data/state.json` first.
- If Gmail history becomes invalid or the state file is corrupt, stop the worker, back up the current `data/state.json`, delete it, run `finance-bootstrap`, then run `finance-sync` once before restarting the worker.
- If the webhook queue looks stuck, inspect `data/queue.jsonl` and replay or remove only after confirming the worker is healthy.
- If the sheet tabs are missing, rerun `finance-bootstrap`; `GoogleSheetsWriter` will create `RawEmails`, `Transactions`, and `EmailTransactionLinks`. Monthly `Transactions MM-YYYY` tabs are created later on demand during transaction upserts. pt_BR monthly-tab formulas use semicolon separators; en_US formulas use commas.
- If parser failures are queued, the minute watcher handles them automatically. Interrupted or failed launches leave `data/parse_failures.jsonl.processing` for retry; after three failed launches the full event moves to `data/parse_failures.failed.jsonl` for manual inspection/requeue.
- If Pub/Sub delivery is enabled, remember it is at-least-once. Duplicate notifications must be safe and should not require manual intervention.

## Known Limitations

- Google Sheets API has a per-minute quota (60 read/write requests per minute per user). During bursts (many unseen messages) the worker may hit HTTP 429. Mitigations:
  - Keep incremental-only mode (seed state so the worker processes only future labeled mail).
  - Use `FINANCE_MAX_MESSAGES_PER_ITERATION` to cap burst processing per poll.
  - The Sheets writer retries HTTP 429 with exponential backoff up to `FINANCE_SHEETS_RETRY_BUDGET_SECONDS`; if the budget is exceeded, the worker stops the current iteration gracefully and resumes on the next poll.
- Legacy Docker-created parse-failure files may be root-owned. The watcher repairs only the `data/` directory and `parse_failures*.jsonl*` ownership when necessary; current Compose services run as the configured host UID/GID.
- Hermes parse-failure repair runs depend on OpenAI Codex quota availability. Failed launches retry on later minute runs up to `FINANCE_PARSE_FAILURE_MAX_ATTEMPTS`, then move to the failed-event file instead of replaying forever.

## Safety Notes

- Never commit Google OAuth secrets, refresh tokens, webhook secrets, or spreadsheet credentials.
- Keep secrets in env vars only.
- Do not turn on the webhook profile unless the public callback path and `FINANCE_WEBHOOK_SECRET` are both configured correctly.
- When Google config is missing, commands should stay in dry-run or no-op mode instead of calling Google APIs.
