# Transactions Channel Routing Plan

## Problem Statement

Finance transaction notifications and background integration status messages must route to a persistent Telegram channel/topic named `Transactions` instead of the Telegram home channel. The behavior should match the persistent-channel pattern used by Jellyfin: a stable channel name is configured by default, normalized into a Telegram target when invoking Hermes, and covered by tests/docs so future runtime changes do not regress to `home-channel`.

## Assumptions And Open Questions

1. `finance_tracker.notifications.TelegramSender` sends direct Telegram Bot API messages using `TELEGRAM_CHAT_ID` / `FINANCE_TELEGRAM_CHAT_ID`; those worker notifications are controlled by Telegram chat ID or `chat_id:thread_id`, not Hermes channel routing.
2. `HERMES_TELEGRAM_CHANNEL` / `FINANCE_HERMES_TELEGRAM_CHANNEL` in `finance_tracker.config.Settings` appears intended for Hermes status/repair routing, not direct Bot API transaction notifications. Verify all call sites before changing semantics.
3. `scripts/run_background_integration.sh` is the likely place where Hermes channel routing must be normalized to either `telegram:#Transactions` or an exact topic target like `telegram:1001800439:119098`, and where prior `home-channel` usage may exist or have existed.
4. `finance-drain-parse-failures` may spawn Hermes for parser repair events. Verify whether it routes messages through Hermes and whether it needs the same persistent `Transactions` target.
5. There are already local in-progress edits touching `.env.example`, `README.md`, `docker-compose.yml`, `finance_tracker/config.py`, `scripts/run_background_integration.sh`, and multiple tests. Workers must inspect current content first and preserve unrelated local changes.
6. The Jellyfin-style convention is an exact Telegram topic/thread target. Use `1001800439:119098` in env and normalize it to `telegram:1001800439:119098` for Hermes.

## Implementation Tasks

1. Audit current Telegram and Hermes routing paths.

   Files:
   - `finance_tracker/config.py`
   - `finance_tracker/notifications.py`
   - `finance_tracker/cli/drain_telegram_notifications.py`
   - `finance_tracker/cli/drain_parse_failures.py`
   - `finance_tracker/worker.py`
   - `finance_tracker/worker_loop.py`
   - `scripts/run_background_integration.sh`
   - `docker-compose.yml`
   - `.env.example`
   - `README.md`
   - `AGENTS.md`

   Change summary:
   - Map every outbound Telegram/Hermes notification path.
   - Distinguish direct Bot API notifications from Hermes `send_message` invocations.
   - Identify any hard-coded `home-channel`, `telegram:home-channel`, default channel, or missing channel target.
   - Do not modify code in this task except for notes if a worker is only assigned audit work.

   Tests:
   - No tests required for audit-only work.
   - Return a short list of exact files/lines that require implementation.

2. Add or confirm settings defaults for the persistent Transactions channel.

   Dependencies:
   - Task 1 must identify whether `Settings.hermes_telegram_channel` is the right config field for Hermes routing.

   Files:
   - `finance_tracker/config.py`
   - `.env.example`
   - `tests/test_notifications.py`

   Change summary:
   - Ensure `Settings.from_env()` defaults `hermes_telegram_channel` to `Transactions`.
   - Continue accepting both `HERMES_TELEGRAM_CHANNEL` and `FINANCE_HERMES_TELEGRAM_CHANNEL` if both are already supported.
   - Ensure `.env.example` documents `HERMES_TELEGRAM_CHANNEL=Transactions` and docs explain exact topic targets.
   - Allow `TELEGRAM_CHAT_ID` to include `:thread_id` when the direct Bot API path should use the same topic.

   Tests:
   - Add or keep a unit test asserting no env vars produces `Settings.from_env().hermes_telegram_channel == "Transactions"`.
   - Add or keep a unit test asserting an explicit env override is respected, if not already covered.
   - Run `pytest tests/test_notifications.py -q`.

3. Route the background Hermes status message to `telegram:1001800439:119098` when configured with the exact Transactions topic.

   Dependencies:
   - Task 2 should establish the default channel name.

   Files:
   - `scripts/run_background_integration.sh`
   - `tests/test_background_integration_script.py`

   Change summary:
   - Default `HERMES_TELEGRAM_CHANNEL` to `Transactions` in the script when unset.
   - Normalize accepted inputs as follows:
     - `telegram:#name` remains unchanged.
      - `telegram:chat_id:thread_id` remains unchanged.
      - `chat_id:thread_id` becomes `telegram:chat_id:thread_id`.
     - `#name` becomes `telegram:#name`.
     - `name` becomes `telegram:#name`.
   - Use the normalized target for the final Hermes `send_message` instruction.
   - Remove any `home-channel` target or wording from this script.
   - Prefer a small shell `case` block rather than a larger helper script.

   Tests:
   - Add or keep `tests/test_background_integration_script.py` assertions that the script contains no `home-channel` and contains the normalization cases above.
   - If the script passes the target to Hermes as text, assert the final Hermes command references the normalized target variable.
   - Run `pytest tests/test_background_integration_script.py -q`.

4. Route parse-failure Hermes repair notifications, if applicable.

   Dependencies:
   - Task 1 must confirm whether `finance-drain-parse-failures` invokes Hermes and whether it posts status updates.

   Files:
   - `finance_tracker/cli/drain_parse_failures.py`
   - `tests/test_parse_failures.py`
   - `finance_tracker/config.py` only if a small shared normalization helper is justified.

   Change summary:
   - If parse-failure draining sends Telegram/Hermes messages, ensure those messages use the same persistent `Transactions` channel default.
   - If it only spawns Hermes for code repair and does not send a Telegram message, document that no code change is required in the worker result.
   - Avoid introducing a broad routing abstraction unless there are at least two real call sites needing the same normalization.

   Tests:
   - If code changes are needed, add a focused test in `tests/test_parse_failures.py` that verifies the Hermes command or prompt includes `telegram:#Transactions` or the normalized target.
   - If no code changes are needed, no test is required beyond existing parse-failure tests.
   - Run `pytest tests/test_parse_failures.py -q`.

5. Confirm direct worker transaction notifications remain correct.

   Dependencies:
   - Task 1 must confirm direct Telegram sending is not Hermes-channel based.

   Files:
   - `finance_tracker/notifications.py`
   - `finance_tracker/worker.py`
   - `finance_tracker/worker_loop.py`
   - `tests/test_worker_loop.py`
   - `tests/test_runtime_commands.py`
   - `tests/test_notifications.py`

   Change summary:
    - Keep direct Telegram Bot API notifications controlled by `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`; support `chat_id:thread_id` for topic delivery.
   - Ensure newly inserted canonical transactions still send exactly once when a `TelegramSender` is configured.
   - Ensure dry-run or missing Telegram config still no-ops safely.

   Tests:
   - Run existing worker notification tests: `pytest tests/test_worker_loop.py tests/test_runtime_commands.py tests/test_notifications.py -q`.
   - Add tests only if the implementation changes direct notification construction.

6. Update runtime documentation.

   Dependencies:
   - Tasks 2 and 3 should define final runtime behavior.

   Files:
   - `README.md`
   - `AGENTS.md`
   - `.env.example`

   Change summary:
   - Document that Hermes/background status messages default to the persistent `Transactions` Telegram channel/topic.
   - Document the accepted `HERMES_TELEGRAM_CHANNEL` values and the normalized target format, if user-facing.
    - Keep direct Bot API transaction notification docs separate from Hermes channel docs: `TELEGRAM_CHAT_ID` still identifies where worker transaction messages are sent and may include `:thread_id`.
   - Preserve the repository rule that `README.md` and `AGENTS.md` must be current before commits.

   Tests:
   - No dedicated docs tests required unless existing tests assert documentation content.
   - Run any tests added in Tasks 2 and 3 after doc edits to catch accidental script/env regressions.

7. Full regression verification.

   Dependencies:
   - All implementation tasks complete.

   Files:
   - No planned file changes.

   Change summary:
   - Run the full test suite and inspect the diff for accidental unrelated changes.
   - Confirm only intended files were modified by the workers.
   - Do not revert pre-existing local changes owned by the user or other agents.

   Tests:
   - `pytest -q`
   - `git diff -- scripts/run_background_integration.sh finance_tracker/config.py .env.example README.md AGENTS.md tests/test_background_integration_script.py tests/test_notifications.py tests/test_parse_failures.py`

## Final Verification Checklist

1. `Settings.from_env().hermes_telegram_channel` defaults to `Transactions` when no channel env vars are set.
2. `HERMES_TELEGRAM_CHANNEL=Transactions`, `HERMES_TELEGRAM_CHANNEL=#Transactions`, and `HERMES_TELEGRAM_CHANNEL=telegram:#Transactions` all route Hermes status messages to `telegram:#Transactions`.
3. `HERMES_TELEGRAM_CHANNEL=1001800439:119098` and `HERMES_TELEGRAM_CHANNEL=telegram:1001800439:119098` both route Hermes status messages to the exact Transactions topic.
4. No implementation file or runtime script contains `home-channel` as the active target.
5. Background integration completion messages explicitly instruct Hermes to send to the normalized Transactions Telegram target.
6. Parse-failure drain behavior is either routed to the same target or explicitly verified as not sending Telegram/Hermes status messages.
7. Direct worker transaction notifications still send via `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` without changing message formatting or dedupe behavior; `TELEGRAM_CHAT_ID` may include `:thread_id` for topic delivery.
8. `.env.example`, `README.md`, and `AGENTS.md` describe the final channel-routing behavior accurately.
9. Focused tests for config/script routing pass.
10. Full `pytest -q` passes.
11. `git status --short` shows only intended changes for the assigned worker, with pre-existing local modifications preserved.
