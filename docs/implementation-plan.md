# Gmail bank transaction emails to Google Sheets

Note: this repository now implements the local production runtime as a labeled-mail sync worker by default.
Pub/Sub push and webhook handling remain available as optional modes, but the supported local container path is
`finance-bootstrap` + `finance-sync` + `finance-worker-loop`.

## Goal

Create an event-driven system that records transaction emails from Gmail into a Google Sheet, so monthly money-in / money-out can be tracked without polling Gmail with an LLM heartbeat.

The system should support at least:
- MACHBANK
- Tenpo
- Global66
- future banks/services
- duplicate or mirrored notifications where more than one service reports the same transaction

## Current context observed from Gmail

I inspected recent Gmail messages matching MACHBANK, Tenpo, and Global66.

Representative transaction email patterns found:

### MACHBANK purchase
Sender: `MACHBANK <contacto@mail.machbank.cl>`
Subject: `Tu compra con MACHBANK 📲`
Example fields present:
- Comercio: `HORCON DE PIEDRA CARLOS E`
- Monto moneda original: `$ 2.000 CLP`
- Monto CLP: `$ 2.000`
- Tarjeta: `Visa Débito`
- Últimos 4 dígitos: `8842`
- Nombre en tarjeta
- Fecha y hora: `16-05-2026 13:44`
- Identificador Visa: `386136602699820`

### MACHBANK outgoing transfer
Sender: `MACHBANK <no-reply@mail.machbank.cl>`
Subject: `Realizaste una transferencia a ...`
Example fields present:
- Fecha: `14/05/2026 - 22:00:36`
- Nombre destinatario
- RUT
- Banco destino: `TENPO PREPAGO`
- Cuenta destino
- Monto: `$170.000`
- Mensaje
- Código de confirmación: `166110429509`

### MACHBANK incoming transfer
Sender: `MACHBANK <noreply@somosmach.com>`
Subject: `Recibiste una transferencia de ...`
Observed in search snippets. Same transaction can appear near-identically as incoming on one account and outgoing on another account, so this is a dedupe / internal-transfer case.

### Tenpo purchase
Sender: `Tenpo <no-reply@tenpo.cl>`
Subject: `Compra`
Example fields present:
- Monto transacción: `$57.502`
- Comercio: `AliExpress`
- Fecha: `15-05-2026`
- Hora: `11:35:34`
- Código de transacción: `P20260515153534413`
- Product/account: `tarjeta Tenpo Prepago`

### Tenpo outgoing transfer
Sender: `Tenpo <no-reply@tenpo.cl>`
Subject: `Comprobante de transferencia exitoso - Tenpo`
Example fields present:
- Monto transferencia: `$ 170.000`
- Nombre del destinatario
- Banco de destino: `BANCO DE CHILE/EDWARDS`
- Nº cuenta de destino
- RUT
- Fecha: `14-05-2026`
- Hora: `20:28:01`
- Mensaje: `Comision Arriendo 814`
- Código de transferencia: `000075117276`

### Tenpo incoming transfer
Sender: `Tenpo <no-reply@tenpo.cl>`
Subject: `Comprobante de transferencia - Tenpo`
Search snippet shows:
- transfer sender/origin
- amount
- successful receipt wording

### Global66 transfer / remittance
Sender: `Global66 <no-reply@sender.global66.com>`
Subjects observed:
- `Hemos realizado tu envío n.º 12115084`
- `Tu transferencia n.° 12115141 ha sido exitosa`
- `... te ha enviado dinero por Global66 - Transacción Nº 12115084`
Example fields present:
- Transaction number: `12115084` / `12115141`
- Monto: `1510 BRL` or `$ 69707 CLP`
- Banco de destino: sometimes blank, sometimes `Banco BCI / MACHBANK`
- Cuenta de destino
- Destinatario
- RUT destinatario, sometimes present
- Comentario
- Expected arrival date for some remittances

Important observation: a single Global66 flow can generate several emails with the same transaction number: sender confirmation, beneficiary notification, later success notification. The sheet must not treat each as separate monthly cashflow.

## Proposed architecture

Use Gmail push notifications rather than cron polling.

Recommended flow:

1. Gmail filters auto-label bank transaction emails with the dedicated label `transactions`.
2. Gmail API `users.watch` watches the Gmail label ID and publishes notifications to Google Cloud Pub/Sub.
3. Pub/Sub push sends notifications to a small authenticated receiver endpoint.
4. The receiver verifies Pub/Sub OIDC/JWT authentication, stores/enqueues the notification, and returns quickly.
5. A worker loads new Gmail history since the last durable `historyId`, fetches only new matching messages, and calls parser logic.
6. Parser extracts structured transaction JSON.
7. Deduper decides whether the event is:
   - new canonical transaction
   - duplicate email for an existing transaction
   - status update for an existing transaction
   - mirror/internal transfer between own accounts
8. Writer upserts rows into Google Sheets idempotently.
9. Raw email events, parse output, and canonical transaction rows are stored separately for audit/debugging.

Important event semantics:
- Pub/Sub is at-least-once; duplicate and out-of-order delivery must be expected.
- Advance `last_history_id` only after raw event persistence and sheet upsert succeed.
- Add a recovery path for expired/invalid Gmail history IDs: fallback to a bounded full resync/backfill from labeled messages.
- Keep the webhook fast; parsing and Sheets writes should not block the Pub/Sub acknowledgement path.

Why not direct Gmail -> Hermes webhook only:
- Gmail does not POST full emails to arbitrary webhooks.
- Gmail `watch` sends only mailbox change notifications via Pub/Sub.
- The receiver must call Gmail History API to retrieve message IDs and full email content.
- Gmail watch expires, usually within about 7 days, so a lightweight renewal job is still needed. This job can be script-only and token-free from an LLM perspective; it does not poll transactions.

## Webhook / async design details

### Components

- `gmail_watch_renew.py`
  - Ensures Gmail watch is active for the transaction label.
  - Runs daily or every 3 days as a script-only cron/systemd timer.
  - No LLM call needed.

- `transaction_webhook_receiver.py`
  - Receives Pub/Sub push notifications.
  - Verifies Pub/Sub OIDC/JWT or equivalent authenticated push token.
  - Decodes Pub/Sub message.
  - Enqueues or durably records work and returns quickly.

- `transaction_worker.py`
  - Reads queued Pub/Sub notifications.
  - Reads stored `last_history_id`.
  - Calls Gmail History API for message changes.
  - Fetches full message bodies.
  - Processes candidates idempotently.
  - Advances `last_history_id` only after successful durable processing.

- `transaction_parser.py`
  - Deterministic first: regex/templates per provider.
  - LLM fallback only for unknown/unparsed formats.
  - Returns strict JSON with confidence and raw evidence.

- `transaction_deduper.py`
  - Builds canonical transaction keys.
  - Detects duplicates/status updates/internal transfers.
  - Produces an upsert decision.

- `sheets_writer.py`
  - Appends raw email events.
  - Upserts canonical transactions.
  - Adds dedupe review rows when uncertain.

- `reconcile_transactions.py`
  - Periodically performs a cheap, deterministic reconciliation over recent labeled messages.
  - Detects missed Pub/Sub notifications, history gaps, or parse failures.
  - Does not call the LLM unless a new unknown template requires fallback extraction.

## Suggested Google Sheet structure

### Tab: `Transactions`

Canonical, deduped transaction rows. This is the main monthly tracking table.

Recommended columns:

1. `canonical_id`
   - Stable internal ID generated by the system.
2. `dedupe_key`
   - Deterministic key used to group duplicate/mirrored events.
3. `transaction_status`
   - Provider lifecycle status: `pending`, `sent`, `successful`, `settled`, `cancelled`, `unknown`.
4. `cashflow_effect`
   - `expense`, `income`, `internal_transfer`, `neutral`, `unknown`.
5. `transaction_type`
   - `card_purchase`, `outgoing_transfer`, `incoming_transfer`, `remittance`, `fee`, `refund`, `adjustment`, `unknown`.
6. `transaction_at`
   - Actual transaction timestamp from the email body.
7. `timezone`
   - Timezone used to interpret the transaction timestamp, e.g. `America/Santiago`.
8. `transaction_date`
   - Date only, for Sheets formulas.
9. `month`
   - `YYYY-MM`, for summaries/pivots.
10. `source_provider`
   - Primary source used for the canonical row: `mach`, `tenpo`, `global66`, etc.
11. `account_provider`
   - Account/card where the movement happened, when known.
12. `account_label`
   - Optional friendly account name, e.g. `MACH principal`, `Tenpo prepago`.
13. `instrument_type`
   - `debit_card`, `prepaid_card`, `bank_account`, `wallet`, `unknown`.
14. `card_last4`
   - Example: MACH purchase includes `8842`.
15. `amount`
   - Signed amount in local reporting currency if possible. Convention: expenses negative, income positive.
16. `currency`
   - Reporting currency, usually `CLP`.
17. `original_amount`
   - Amount exactly in original currency, if different or explicitly stated.
18. `original_currency`
   - Currency from the email body.
19. `settled_amount`
   - Final settled/reporting amount when a later status update provides better information.
20. `settled_currency`
   - Currency for `settled_amount`.
21. `clp_amount`
   - CLP amount when available.
22. `merchant`
   - For card purchases, e.g. `AliExpress`, `HORCON DE PIEDRA CARLOS E`.
23. `counterparty_name`
   - Sender/recipient for transfers.
24. `counterparty_rut_masked`
   - Store masked RUT or hash, not full RUT, unless you explicitly want full PII in Sheets.
25. `counterparty_bank`
   - Destination/origin bank when present.
26. `counterparty_account_masked`
   - Masked destination/origin account.
27. `reference_code`
   - Provider transaction code: Visa identifier, Tenpo code, MACH confirmation, Global66 transaction number.
28. `message_or_comment`
   - Transfer message/comment.
29. `category`
   - Manual or rules-based category: groceries, rent, transport, subscriptions, etc.
30. `subcategory`
   - Optional finer category.
31. `notes`
   - Manual notes.
32. `confidence`
   - Parser confidence, e.g. `high`, `medium`, `low`.
33. `needs_review`
   - Boolean.
34. `transfer_group_id`
   - Used to link two or more legs of an internal transfer.
35. `related_providers`
   - Providers that reported the same transaction.
36. `created_at`
   - Row creation timestamp.
37. `updated_at`
   - Last update timestamp.

### Tab: `RawEmails`

Append-only audit log.

Columns:
- `gmail_message_id`
- `gmail_thread_id`
- `gmail_history_id`
- `received_at`
- `from`
- `subject`
- `snippet`
- `raw_email_hash`
- `provider_detected`
- `parser_version`
- `parsed_at`
- `parse_status`
- `canonical_id`
- `raw_json`
- `error`

This tab prevents data loss and makes reprocessing possible if parsers improve.

### Tab: `EmailTransactionLinks`

Link table for many-to-one or many-to-many relationships between raw emails and canonical transactions.

Columns:
- `gmail_message_id`
- `canonical_id`
- `relationship`
  - `primary_source`, `duplicate`, `status_update`, `mirror_leg`, `ignored_promo`, `parse_failed`
- `created_at`

This is cleaner than comma-separated email IDs inside `Transactions`.

### Tab: `Accounts`

User-maintained account registry.

Columns:
- `account_id`
- `provider`
- `account_label`
- `account_type`
- `currency`
- `known_card_last4`
- `known_account_masked`
- `owner_name`
- `is_own_account`
- `active`

This is essential for identifying internal transfers and avoiding double-counted income/expense.

### Tab: `Rules`

Manual categorization and normalization rules.

Columns:
- `rule_id`
- `match_field`
- `match_type`
- `pattern`
- `normalized_merchant`
- `category`
- `subcategory`
- `cashflow_effect_override`
- `active`

Examples:
- `merchant contains LIDER` -> `Groceries`
- `merchant contains ALIEXPRESS` -> `Shopping`
- `message contains Arriendo` -> `Rent / Housing`

### Tab: `DedupeReview`

Rows where the system is unsure.

Columns:
- `candidate_group_id`
- `candidate_email_ids`
- `candidate_transactions_json`
- `reason`
- `suggested_action`
- `reviewed_by_user`
- `resolution`

### Tab: `MonthlySummary`

Formula or pivot-driven summary.

Useful fields:
- month
- total income
- total expenses
- net cashflow
- internal transfers excluded
- by category
- by provider/account

## Deduplication strategy

Use layered matching rather than a single key.

### Strong identifiers

Use when available:
- Tenpo `Código de transacción` / `Código de transferencia`
- MACH `Identificador Visa` for card purchases
- MACH `Código de confirmación` for transfers
- Global66 transaction number, e.g. `12115084`
- Gmail `message_id` only for raw email uniqueness, not transaction uniqueness

### Canonical key examples

Card purchase:
`provider:type:reference_code`

Fallback for card purchase:
`provider:type:transaction_at_rounded:amount:currency:merchant:card_last4`

Transfer:
`provider:type:reference_code`

Fallback transfer:
`transaction_at_rounded:amount:currency:counterparty_name:counterparty_bank:account_masked`

Global66 multi-email flow:
`global66:transaction_number`

### Mirrored/internal transfers

A transfer between two of your own accounts can generate both outgoing and incoming emails. It should usually be excluded from monthly income/expense totals.

Recommended model:
- Keep each bank movement as a leg when it is useful for auditability.
- Link both legs with one `transfer_group_id`.
- Mark the group as `cashflow_effect = internal_transfer` / `neutral` for monthly summary purposes.
- Do not auto-delete either leg; preserve raw source emails and link them.

Detection rules:
- Same or very close timestamp.
- Same amount/currency or known FX/remittance relationship.
- Counterparty name matches your name or an account in `Accounts` marked `is_own_account = true`.
- Destination/source bank/account matches another known own account.
- Shared provider reference when available.

For uncertain cases, do not auto-delete. Link rows under one `transfer_group_id` and mark `needs_review = true`.

### Status updates

Global66 can send “sent”, “beneficiary notified”, and “successful” emails for one transaction. Store one canonical transaction and update:
- `status`
- `updated_at`
- `related_email_ids`
- any better-known fields

## Parser approach

Start with deterministic parsers for known templates:

- `parse_mach_purchase()`
- `parse_mach_transfer_out()`
- `parse_mach_transfer_in()`
- `parse_tenpo_purchase()`
- `parse_tenpo_transfer_out()`
- `parse_tenpo_transfer_in()`
- `parse_global66_transaction()`

Only call the agent/LLM when:
- sender/subject is recognized but deterministic extraction fails
- a new bank/template appears
- fields conflict and need classification

The LLM should return strict JSON only, with evidence snippets and confidence.

## Gmail filtering plan

Create Gmail filters that apply label `transactions` to likely transaction emails.

Initial sender/subject candidates:

MACHBANK:
- from `contacto@mail.machbank.cl` subject `Tu compra con MACHBANK`
- from `no-reply@mail.machbank.cl` subject contains `Realizaste una transferencia`
- from `noreply@somosmach.com` subject contains `Recibiste una transferencia`

Tenpo:
- from `no-reply@tenpo.cl` subject `Compra`
- from `no-reply@tenpo.cl` subject contains `Comprobante de transferencia`
- exclude promotional sender `paratodos@tenpo.cl` unless specific transaction templates are discovered there

Global66:
- from `no-reply@sender.global66.com`
- subject contains `Transacción`, `transferencia`, `envío`, `ha sido exitosa`, or `te ha enviado dinero`

Avoid broad `Tenpo` searches because many promotional Tenpo emails were observed from `paratodos@tenpo.cl`.

## Implementation plan

### Phase 1: Sheet and schema

1. Create the Google Sheet manually or via API after confirmation.
2. Add tabs:
   - `Transactions`
   - `RawEmails`
   - `Accounts`
   - `Rules`
   - `DedupeReview`
   - `MonthlySummary`
3. Add the columns listed above.
4. Fill `Accounts` with known own accounts/cards:
   - MACH card ending `8842` observed.
   - Other account identifiers should be added by the user or masked from emails.

### Phase 2: Gmail label and filters

1. Create label `transactions`.
2. Add Gmail filters for the sender/subject patterns above.
3. Backfill label on recent messages for testing.
4. Verify search query returns transaction emails but excludes promos.

### Phase 3: Read-only backfill parser

1. Fetch the last 30-90 days of labeled emails.
2. Parse them locally into JSON.
3. Write a CSV or dry-run report, not the final sheet yet.
4. Review duplicates/internal transfers.
5. Tune regex parsers and rules.

### Phase 4: Sheets writer

1. Implement append/upsert logic.
2. Write `RawEmails` first.
3. Upsert `Transactions` by `canonical_id` / `dedupe_key`.
4. Add uncertain matches to `DedupeReview`.
5. Do not overwrite manual `category`, `subcategory`, or `notes` unless explicitly configured.

### Phase 5: Event-driven Gmail watch

1. Enable Gmail API and Pub/Sub in Google Cloud.
2. Create Pub/Sub topic for Gmail watch notifications.
3. Grant Gmail publisher permission to the topic.
4. Call Gmail `users.watch` for label `transactions`.
5. Persist returned `historyId` and expiration.
6. Configure Pub/Sub push subscription to the receiver endpoint.
7. Receiver handles Pub/Sub event, then uses Gmail History API to fetch new messages.

### Phase 6: Watch renewal without LLM polling

1. Add a script-only scheduled job or systemd timer to renew Gmail watch before expiry.
2. This is not transaction polling and does not need the agent/LLM.
3. Alert only if renewal fails.

### Phase 7: Production hardening

1. Add idempotency locks around each Gmail message ID.
2. Store state atomically.
3. Add retry behavior for Sheets API failures.
4. Log parse failures with enough context to debug.
5. Add a `--reprocess MESSAGE_ID` command for manual repair.
6. Add a `--backfill after before` command for historical imports.

## Files likely to be created/changed

A good local project layout would be:

- `finance_tracker/config.py`
- `finance_tracker/gmail_client.py`
- `finance_tracker/gmail_watch.py`
- `finance_tracker/webhook_receiver.py`
- `finance_tracker/parsers/base.py`
- `finance_tracker/parsers/mach.py`
- `finance_tracker/parsers/tenpo.py`
- `finance_tracker/parsers/global66.py`
- `finance_tracker/dedupe.py`
- `finance_tracker/sheets.py`
- `finance_tracker/state.py`
- `finance_tracker/rules.py`
- `finance_tracker/agent_extract.py`
- `scripts/backfill_transactions.py`
- `scripts/renew_gmail_watch.py`
- `scripts/test_parse_message.py`
- `tests/test_parse_mach.py`
- `tests/test_parse_tenpo.py`
- `tests/test_parse_global66.py`
- `tests/test_dedupe.py`

If implemented inside Hermes, store secrets in `~/.hermes/.env` as env vars, not scattered JSON files.

Suggested env vars:

- `FINANCE_SHEET_ID`
- `FINANCE_GMAIL_LABEL`
- `FINANCE_GMAIL_LABEL_ID`
- `FINANCE_PUBSUB_TOPIC`
- `FINANCE_WEBHOOK_SECRET`
- `FINANCE_STATE_PATH`
- `FINANCE_QUEUE_PATH` or external queue URL if not using local disk

Google OAuth credentials should continue using the existing Hermes Google Workspace env-var setup.

## Tests / validation

### Parser tests

Use captured anonymized email bodies as fixtures.

Assertions:
- MACH purchase extracts merchant, amount, CLP amount, card last4, timestamp, Visa identifier.
- MACH outgoing transfer extracts amount, recipient, destination bank/account, RUT masked, confirmation code.
- Tenpo purchase extracts amount, merchant, date/time, transaction code.
- Tenpo transfer extracts amount, destination info, message, transfer code.
- Global66 groups several emails with the same transaction number.

### Dedupe tests

Cases:
- Same Gmail message processed twice -> no duplicate transaction.
- Global66 sent + beneficiary + success emails -> one canonical transaction.
- MACH outgoing + Tenpo incoming for same own-account transfer -> internal transfer / neutral cashflow.
- Similar amount but different timestamp/merchant -> not duplicate.

### Integration tests

- Backfill 10-20 recent emails in dry-run mode.
- Verify the generated rows match expected fields.
- Append to a test Google Sheet.
- Re-run same backfill and verify row counts do not increase incorrectly.
- Simulate Pub/Sub notification with a known Gmail history ID.
- Simulate duplicate and out-of-order Pub/Sub delivery.
- Simulate expired/invalid Gmail history ID and verify bounded resync behavior.
- Verify receiver writes/enqueues quickly and worker performs the slow processing.
- Verify receiver writes only new messages.
- Verify `MonthlySummary` is derived from `Transactions`, not manually edited.

## Risks and tradeoffs

- Gmail watch is not a generic webhook: it requires Pub/Sub and History API handling.
- Gmail watch expires; renewal is required. This is a small script-only schedule, not a token-wasting LLM cron.
- Gmail history can expire or have gaps; implement bounded resync and reconciliation.
- Pub/Sub retries can replay events; all processing and sheet writes must be idempotent.
- Emails can be delayed, duplicated, threaded oddly, or contain HTML/noisy bodies.
- Email templates can drift or change localization/formatting, breaking regex parsers.
- Some providers send promotional emails from similar senders; filters must be conservative.
- Sheets API quota/rate limits and concurrent writes can cause partial failures; use retries and atomic state updates.
- Sensitive data appears in emails: RUTs, account numbers, names. Prefer masking or hashing before writing to Sheets and limit Sheet sharing.
- Internal transfers are the hardest part. A review tab is safer than silently dropping ambiguous rows.
- Exchange-rate/remittance flows can have original currency and CLP settlement amounts; keep both fields.
- When parsers improve, historical rows may need controlled reprocessing without overwriting manual categories/notes.

## Open questions

1. Do you want full RUT/account numbers in Sheets, or masked/hashed only?
2. Should transfers between your own accounts be hidden from monthly income/expense by default?
3. Do you want the system to auto-categorize merchants, or only fill category via manual rules?
4. Should historical backfill import all available emails or start from a recent cutoff, e.g. this month / last 90 days?
5. Where should the receiver run: local Hermes gateway/webhook, Cloud Run, or another always-on host?
6. Should the parser be deterministic-only at first, with agent fallback added later, or use the agent from day one for unknown formats?

## Recommended next step

Start with Phase 1-3 as a dry-run backfill. That will validate the schema and dedupe rules using real emails before creating the live webhook pipeline.
