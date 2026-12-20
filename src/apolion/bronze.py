"""Bronze layer: validated, faithful, text-only copies of the source extracts.

Bronze adds ingestion metadata and never alters a value, so it is an audit copy
of what the source sent (ADR-005).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from apolion.config import ENTITIES, SOURCE_ENCODING, SOURCE_SCHEMA


class SchemaError(ValueError):
    """A source extract does not satisfy the data contract in config.SOURCE_SCHEMA."""


def read_source(source_dir: str | Path, entity: str) -> pd.DataFrame:
    """Read one extract as text and enforce its column contract."""
    path = Path(source_dir) / f"{entity}.csv"
    if not path.exists():
        raise FileNotFoundError(f"missing source extract: {path}")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=SOURCE_ENCODING)
    missing = [c for c in SOURCE_SCHEMA[entity] if c not in raw.columns]
    if missing:
        raise SchemaError(f"{path.name} is missing required column(s): {', '.join(missing)}")
    return raw


def read_sources(source_dir: str | Path) -> dict[str, pd.DataFrame]:
    """Read and validate every extract. Call before touching any warehouse file."""
    return {entity: read_source(source_dir, entity) for entity in ENTITIES}


def load_bronze(frames: dict[str, pd.DataFrame], con: sqlite3.Connection, batch_id: str, ingested_at: str) -> dict[str, int]:
    """Write validated extracts into ``bronze_<entity>`` as text. Returns row counts."""
    counts: dict[str, int] = {}
    for entity in ENTITIES:
        raw = frames[entity].copy()
        raw["_batch_id"] = batch_id
        raw["_ingested_at"] = ingested_at
        raw["_source_file"] = f"{entity}.csv"
        raw["_row_num"] = list(range(1, len(raw) + 1))
        raw.to_sql(f"bronze_{entity}", con, if_exists="replace", index=False)
        counts[entity] = len(raw)
    return counts
