"""Gold layer: dimensional model built by SQL scripts (sql/gold/*.sql).

Scripts run in lexical order, so the numeric prefixes define dependencies. Gold is
set-based SQL on purpose: analysts can review it and dbt can adopt it later (ADR-002).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from apolion.config import SQL_GOLD_DIR


def apply_gold(con: sqlite3.Connection, sql_dir: str | Path = SQL_GOLD_DIR) -> list[str]:
    files = sorted(Path(sql_dir).glob("*.sql"))
    if not files:
        # A configuration problem, not a source-data problem: must not be reported as invalid_source.
        raise RuntimeError(f"no gold SQL scripts found in {sql_dir}")
    for script in files:
        con.executescript(script.read_text(encoding="utf-8"))
    return [f.name for f in files]
