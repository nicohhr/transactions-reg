from __future__ import annotations

import shlex
import subprocess
from pathlib import Path


def _normalize_channel(channel: str) -> str:
    completed = subprocess.run(
        [
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            (
                f'channel={shlex.quote(channel)}\n'
                'case "$channel" in\n'
                '  telegram:*) target="$channel" ;;\n'
                '  *:*) target="telegram:$channel" ;;\n'
                '  \\#*) target="telegram:$channel" ;;\n'
                '  *) target="telegram:#$channel" ;;\n'
                'esac\n'
                'printf "%s" "$target"\n'
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def test_background_integration_script_targets_transactions_channel() -> None:
    script = Path("scripts/run_background_integration.sh").read_text()

    assert "home-channel" not in script
    assert 'HERMES_TELEGRAM_CHANNEL="${HERMES_TELEGRAM_CHANNEL:-Transactions}"' in script
    assert 'telegram:*) HERMES_TELEGRAM_TARGET="$HERMES_TELEGRAM_CHANNEL" ;;' in script
    assert '*:*) HERMES_TELEGRAM_TARGET="telegram:$HERMES_TELEGRAM_CHANNEL" ;;' in script
    assert '\\#*) HERMES_TELEGRAM_TARGET="telegram:$HERMES_TELEGRAM_CHANNEL" ;;' in script
    assert '*) HERMES_TELEGRAM_TARGET="telegram:#$HERMES_TELEGRAM_CHANNEL" ;;' in script
    assert 'Use send_message to send a Telegram message to ${HERMES_TELEGRAM_TARGET}' in script
    assert "Transactions-channel" not in script
    assert _normalize_channel("Transactions") == "telegram:#Transactions"
    assert _normalize_channel("#Transactions") == "telegram:#Transactions"
    assert _normalize_channel("telegram:#Transactions") == "telegram:#Transactions"
    assert _normalize_channel("1001800439:119098") == "telegram:1001800439:119098"
    assert _normalize_channel("telegram:1001800439:119098") == "telegram:1001800439:119098"
