from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Any, Iterator


@dataclass
class State:
    last_history_id: str | None = None
    watch_expiration: str | None = None
    processed_message_ids: list[str] = field(default_factory=list)


class JsonStateStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> State:
        if not self.path.exists():
            return State()
        try:
            data = json.loads(self.path.read_text())
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"State file {self.path} is not valid JSON. Back it up or delete it, then rerun bootstrap.") from exc
        return State(**data)

    def save(self, state: State) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(state.__dict__, indent=2, sort_keys=True))
        tmp.replace(self.path)

    @contextmanager
    def transaction(self) -> Iterator[State]:
        state = self.load()
        yield state
        self.save(state)


class JsonlQueue:
    def __init__(self, path: Path):
        self.path = path

    def _processing_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".processing")

    def enqueue(self, item: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def drain(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.path.unlink()
        return [json.loads(line) for line in lines if line.strip()]

    def claim(self) -> tuple[list[dict[str, Any]], Path | None]:
        processing_path = self._processing_path()
        source_path: Path | None = None

        if processing_path.exists():
            source_path = processing_path
        elif self.path.exists():
            self.path.replace(processing_path)
            source_path = processing_path

        if source_path is None:
            return [], None

        lines = source_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()], source_path

    def ack(self, source_path: Path | None) -> None:
        if source_path is None:
            return
        if source_path.exists():
            source_path.unlink()

    def replace_claimed(self, items: list[dict[str, Any]], source_path: Path | None) -> None:
        """Persist the unhandled tail of a claimed batch without losing new enqueues."""
        if source_path is None:
            return
        if not items:
            self.ack(source_path)
            return

        source_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = source_path.with_suffix(source_path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(item, sort_keys=True) + "\n")
        tmp.replace(source_path)
