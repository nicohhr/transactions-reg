#!/usr/bin/env bash
set -euo pipefail

cd /home/nico/transactions-reg

LOG_DIR="/home/nico/transactions-reg/.hermes_tmp"
mkdir -p "$LOG_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/integration_${TS}.log"
REVIEW_LOG="$LOG_DIR/review_${TS}.log"

exec > >(tee -a "$LOG_FILE") 2>&1

echo "[$(date --iso-8601=seconds)] Starting background integration run"

echo "Using Codex model gpt-5.4-mini for coding tasks"
export FINANCE_SHEET_ID="1kg99tVTQQ1KmKY0CEQ9DX2GTA1CNPdDBzzkhl75vJcw"
export FINANCE_PUBSUB_TOPIC="nico-transactions"
export HERMES_ACCEPT_HOOKS=1
HERMES_TELEGRAM_CHANNEL="${HERMES_TELEGRAM_CHANNEL:-Transactions}"
case "$HERMES_TELEGRAM_CHANNEL" in
  telegram:*) HERMES_TELEGRAM_TARGET="$HERMES_TELEGRAM_CHANNEL" ;;
  *:*) HERMES_TELEGRAM_TARGET="telegram:$HERMES_TELEGRAM_CHANNEL" ;;
  \#*) HERMES_TELEGRAM_TARGET="telegram:$HERMES_TELEGRAM_CHANNEL" ;;
  *) HERMES_TELEGRAM_TARGET="telegram:#$HERMES_TELEGRAM_CHANNEL" ;;
esac

IMPLEMENT_PROMPT=$(cat <<'EOF'
You are finishing the finance Gmail tracker integration in /home/nico/transactions-reg.

Mandatory constraints:
- Use model gpt-5.4-mini.
- Complete the remaining implementation for a local containerized production runtime.
- All code changes must stay inside this repo.
- Add AGENTS.md explaining architecture, operations, env vars, runtime modes, and recovery steps.
- Prefer the simplest architecture that can truly run locally on this machine.
- Do not require a public webhook if that is impractical; implement a practical local runtime mode.
- Keep dry-run defaults safe when not configured.
- Preserve env-var-based secret handling.

Known facts:
- Real Google auth is available on this machine with gmail.modify and spreadsheets scopes.
- Use sheet ID 1kg99tVTQQ1KmKY0CEQ9DX2GTA1CNPdDBzzkhl75vJcw.
- Pub/Sub topic short name requested by user: nico-transactions.
- Local runtime target is containerized and should run in background on this machine.
- Existing tests already pass.

Deliverables to implement:
1. Container/runtime orchestration for local use (docker compose if appropriate).
2. A runnable local background service path for production use.
3. Project AGENTS.md.
4. Any code changes, docs, scripts, env examples needed to support the real runtime.
5. Tests covering any new behavior.
6. Update README/docs to reflect actual supported runtime.

Strong preference:
- If full Gmail watch + Pub/Sub push cannot be made self-contained locally without unknown cloud config, implement a production-usable local polling/sync worker mode as the default runnable path while keeping watch/webhook support available as an optional mode.
- Include sheet bootstrap/init support if missing.
- Include a way to run a real sync against labeled Gmail messages and write to the live sheet.

Before finishing:
- Run pytest.
- Build/validate Docker/runtime artifacts.
- Print a concise summary of changed files, runtime entrypoints, and exact commands to launch production locally.
EOF
)

codex exec -m gpt-5.4-mini -s workspace-write "$IMPLEMENT_PROMPT"

echo "[$(date --iso-8601=seconds)] Primary Codex implementation pass finished"

REVIEW_PROMPT=$(cat <<'EOF'
Review the current /home/nico/transactions-reg repo after the integration changes.

Tasks:
- Inspect the code, Docker/runtime files, AGENTS.md, and docs.
- Fix any correctness, operational, or documentation gaps you find.
- Pay special attention to: container startup, env handling, real Gmail/Sheets runtime flow, and user-operability.
- Ensure tests remain green.

Before finishing:
- Run pytest.
- Print a concise summary of any fixes made and remaining known limitations, if any.
EOF
)

codex exec -m gpt-5.4-mini -s workspace-write "$REVIEW_PROMPT" | tee "$REVIEW_LOG"

echo "[$(date --iso-8601=seconds)] Review Codex pass finished"

if [ -d .venv ]; then
  . .venv/bin/activate
fi
pytest -q

if [ -f docker-compose.yml ] || [ -f docker-compose.yaml ] || [ -f compose.yaml ]; then
  COMPOSE_FILE="docker-compose.yml"
  [ -f docker-compose.yaml ] && COMPOSE_FILE="docker-compose.yaml"
  [ -f compose.yaml ] && COMPOSE_FILE="compose.yaml"
  echo "[$(date --iso-8601=seconds)] Building and starting containers with $COMPOSE_FILE"
  docker compose -f "$COMPOSE_FILE" up -d --build
  docker compose -f "$COMPOSE_FILE" ps
else
  echo "No compose file found after Codex run; skipping container startup" >&2
fi

python3 - <<'PY'
from pathlib import Path
for path in [Path('/home/nico/transactions-reg/AGENTS.md'), Path('/home/nico/transactions-reg/README.md')]:
    print(f'CHECK {path}:', path.exists())
PY

STATUS_MESSAGE=$(cat <<EOF
transactions-reg background integration finished.

Repo: /home/nico/transactions-reg
Sheet: https://docs.google.com/spreadsheets/d/1kg99tVTQQ1KmKY0CEQ9DX2GTA1CNPdDBzzkhl75vJcw/edit
Log: $LOG_FILE

Next step: inspect the latest repo state, test results, and any running containers from this finished background run.
EOF
)

hermes --yolo -z "Use send_message to send a Telegram message to ${HERMES_TELEGRAM_TARGET} with exactly this content, verbatim between the markers. Do not do anything else.
BEGIN_MESSAGE
$STATUS_MESSAGE
END_MESSAGE"

echo "[$(date --iso-8601=seconds)] Background integration run complete"
