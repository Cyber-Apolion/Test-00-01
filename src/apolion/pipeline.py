"""End-to-end orchestration: bronze -> silver -> gold -> data quality.

Each run is a full refresh: the SQLite warehouse is rebuilt from the source
extracts (ADR-004). Sources are validated before the existing warehouse is
removed, so a bad extract never destroys the last good build.

Every run, successful or not, appends one JSON line to ``pipeline_runs.jsonl``
next to the database. That log is outside the warehouse, so it survives full
refreshes and gives run history for observability.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from apolion.config import DEFAULT_DB_PATH, DEFAULT_RAW_DIR, SQL_GOLD_DIR
from apolion.layers import SchemaError, build_silver, load_bronze, read_sources
from apolion.quality import (
    CheckOutcome,
    DataQualityError,
    DQCheck,
    default_checks,
    failed_critical,
    persist_outcomes,
    run_checks,
)

logger = logging.getLogger("apolion.pipeline")
RUN_LOG_NAME = "pipeline_runs.jsonl"


@dataclass
class RunReport:
    batch_id: str
    bronze_rows: dict[str, int]
    silver_counts: dict[str, int]
    checks: list[CheckOutcome] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not failed_critical(self.checks)


def apply_gold(con: sqlite3.Connection, sql_dir: str | Path = SQL_GOLD_DIR) -> list[str]:
    """Execute gold SQL scripts in lexical order (prefix numbers define dependencies)."""
    files = sorted(Path(sql_dir).glob("*.sql"))
    if not files:
        raise FileNotFoundError(f"no gold SQL scripts found in {sql_dir}")
    for script in files:
        con.executescript(script.read_text(encoding="utf-8"))
    return [f.name for f in files]


def append_run_log(log_path: Path, record: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


def run_pipeline(
    source_dir: str | Path = DEFAULT_RAW_DIR,
    db_path: str | Path = DEFAULT_DB_PATH,
    *,
    sql_dir: str | Path = SQL_GOLD_DIR,
    extra_checks: list[DQCheck] | tuple[DQCheck, ...] = (),
    run_ts: datetime | None = None,
) -> RunReport:
    run_ts = run_ts or datetime.now(timezone.utc)
    batch_id = f"batch_{run_ts:%Y%m%dT%H%M%SZ}"
    db_path = Path(db_path)
    log_path = db_path.with_name(RUN_LOG_NAME)
    started = time.perf_counter()
    metrics: dict = {"batch_id": batch_id, "started_at": run_ts.isoformat(), "source_dir": str(source_dir)}

    con: sqlite3.Connection | None = None
    try:
        logger.info("batch %s: validating sources in %s", batch_id, source_dir)
        frames = read_sources(source_dir)  # fails before the warehouse is touched

        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()  # full refresh
        con = sqlite3.connect(db_path)

        logger.info("batch %s: loading bronze", batch_id)
        metrics["bronze_rows"] = load_bronze(frames, con, batch_id, run_ts.isoformat())

        logger.info("batch %s: building silver", batch_id)
        metrics["silver"] = build_silver(con)

        logger.info("batch %s: building gold", batch_id)
        apply_gold(con, sql_dir)

        logger.info("batch %s: running data-quality checks", batch_id)
        outcomes = run_checks(con, default_checks() + list(extra_checks), batch_id, run_ts)
        persist_outcomes(con, outcomes)

        failures = failed_critical(outcomes)
        report = RunReport(batch_id, metrics["bronze_rows"], metrics["silver"], outcomes)
        message = "critical data-quality checks failed: " + ", ".join(f.check_name for f in failures) if failures else ""
        metrics.update(
            status="dq_failed" if failures else "success",
            message=message,
            warnings=[o.check_name for o in outcomes if not o.passed and o.severity == "warning"],
        )
        con.commit()
        if failures:
            logger.error("batch %s: %s", batch_id, message)
            raise DataQualityError(message)
        logger.info("batch %s: success", batch_id)
        return report
    except DataQualityError:
        raise
    except Exception as exc:  # record unexpected failures (including bad sources) before propagating
        metrics.update(status="error", message=f"{type(exc).__name__}: {exc}")
        if isinstance(exc, (FileNotFoundError, SchemaError)):
            # Expected, user-correctable problem: report the message, not a traceback.
            logger.error("batch %s: invalid source: %s", batch_id, exc)
        else:
            logger.error("batch %s: unexpected pipeline error: %s", batch_id, exc, exc_info=True)
        if con is not None:
            con.rollback()
        raise
    finally:
        metrics["duration_seconds"] = round(time.perf_counter() - started, 3)
        append_run_log(log_path, metrics)
        if con is not None:
            con.close()
