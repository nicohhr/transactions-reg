from __future__ import annotations

import os
from pathlib import Path
import subprocess


def test_parse_failure_watcher_invokes_bounded_single_event_drain(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "scripts" / "run_parse_failure_watcher.sh"
    fake_python = tmp_path / "fake-python"
    fake_python.write_text("#!/usr/bin/env bash\nprintf '%s\\n' \"$*\"\n", encoding="utf-8")
    fake_python.chmod(0o755)
    (tmp_path / "data").mkdir()

    env = os.environ.copy()
    env.update(
        {
            "FINANCE_WATCHER_REPO_ROOT": str(tmp_path),
            "FINANCE_WATCHER_PYTHON": str(fake_python),
            "FINANCE_PARSE_FAILURE_QUEUE_PATH": str(tmp_path / "data" / "parse_failures.jsonl"),
        }
    )
    result = subprocess.run([str(script)], env=env, check=True, capture_output=True, text=True)

    assert result.stdout.strip() == (
        f"-m finance_tracker.cli.drain_parse_failures "
        f"--queue-path {tmp_path / 'data' / 'parse_failures.jsonl'} --max-events 1"
    )
