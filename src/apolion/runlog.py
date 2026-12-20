"""Append-only operational log: one JSON object per line, one line per run (ADR-010)."""

from __future__ import annotations

import json
from pathlib import Path


def append_run_log(log_path: Path, record: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")


def read_run_log(log_path: Path) -> list[dict]:
    if not log_path.exists():
        return []
    with log_path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
