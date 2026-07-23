#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${FINANCE_WATCHER_REPO_ROOT:-/home/nico/transactions-reg}"
cd "$REPO_ROOT"

QUEUE_PATH="${FINANCE_PARSE_FAILURE_QUEUE_PATH:-$REPO_ROOT/data/parse_failures.jsonl}"
PYTHON_BIN="${FINANCE_WATCHER_PYTHON:-$REPO_ROOT/.venv/bin/python}"
RUNTIME_DIR="$REPO_ROOT/.hermes_tmp"
mkdir -p "$RUNTIME_DIR"
mkdir -p "$(dirname "$QUEUE_PATH")"

exec 9>"$RUNTIME_DIR/parse_failure_watcher.lock"
flock -n 9 || exit 0

repair_queue_ownership() {
  local artifact
  local queue_dir
  local ownership_ok=1
  queue_dir="$(dirname "$QUEUE_PATH")"
  [[ -w "$queue_dir" ]] || ownership_ok=0
  for artifact in \
    "$QUEUE_PATH" \
    "$QUEUE_PATH.processing" \
    "$QUEUE_PATH.lock" \
    "${QUEUE_PATH%.jsonl}.handled.jsonl" \
    "${QUEUE_PATH%.jsonl}.failed.jsonl"; do
    if [[ -e "$artifact" && ! -w "$artifact" ]]; then
      ownership_ok=0
    fi
  done
  if [[ "$ownership_ok" -eq 1 ]]; then
    return
  fi

  # The deployed container historically ran as root. Repair only the queue
  # directory and parse-failure artifacts before invoking the host-side CLI.
  docker compose run --rm --no-deps --user root --entrypoint sh worker -c \
    'chown "$1:$2" /app/data; find /app/data -maxdepth 1 -name "parse_failures*.jsonl*" -exec chown "$1:$2" {} +' \
    watcher "$(id -u)" "$(id -g)"
}

repair_queue_ownership

"$PYTHON_BIN" -m finance_tracker.cli.drain_parse_failures \
  --queue-path "$QUEUE_PATH" \
  --max-events 1
