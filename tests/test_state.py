from __future__ import annotations

import json
from pathlib import Path

from finance_tracker.state import JsonStateStore, JsonlQueue, State


def test_json_state_store_raises_clear_error_for_corrupt_json(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text("{not json}", encoding="utf-8")

    try:
        JsonStateStore(state_path).load()
    except RuntimeError as exc:
        assert "not valid JSON" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected RuntimeError")


def test_jsonl_queue_claim_reuses_processing_file_until_ack(tmp_path: Path) -> None:
    queue_path = tmp_path / "queue.jsonl"
    queue = JsonlQueue(queue_path)
    queue.enqueue({"historyId": "10"})

    notifications, source_path = queue.claim()

    assert notifications == [{"historyId": "10"}]
    assert source_path == queue_path.with_suffix(".jsonl.processing")
    assert source_path.exists()
    assert not queue_path.exists()

    queue.ack(source_path)
    assert not source_path.exists()


def test_jsonl_queue_claim_prefers_unprocessed_batch_after_restart(tmp_path: Path) -> None:
    queue_path = tmp_path / "queue.jsonl"
    processing_path = queue_path.with_suffix(".jsonl.processing")
    processing_path.write_text(json.dumps({"historyId": "10"}) + "\n", encoding="utf-8")

    notifications, source_path = JsonlQueue(queue_path).claim()

    assert notifications == [{"historyId": "10"}]
    assert source_path == processing_path
