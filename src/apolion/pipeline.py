"""End-to-end orchestration: validate -> bronze -> silver -> gold -> quality -> publish.

Protocol of one run (ADR-004, ADR-014):

1. Take the build lock. If another run holds it, stop without touching any file.
2. Validate every source extract. A failure stops here, before any warehouse write.
3. Build the candidate warehouse: bronze, silver, gold, then the quality checks.
4. Critical check failed: quarantine the candidate. The published warehouse is untouched.
5. All critical checks passed: atomically publish the candidate.
6. Append exactly one record to the run log, whatever the outcome (ADR-010).
"""

from __future__ import annotations

import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from apolion.bronze import SchemaError, load_bronze, read_sources
from apolion.config import DEFAULT_DB_PATH, DEFAULT_RAW_DIR, RUN_LOG_FILENAME, SQL_GOLD_DIR
from apolion.gold import apply_gold
from apolion.publish import BuildInProgress, build_lock, candidate_path, publish, quarantine
from apolion.quality import (
    CheckOutcome,
    DataQualityError,
    DQCheck,
    default_checks,
    failed_critical,
    persist_outcomes,
    run_checks,
)
from apolion.runlog import append_run_log
from apolion.silver import build_silver

logger = logging.getLogger("apolion.pipeline")


@dataclass
class RunReport:
    batch_id: str
    bronze_rows: dict[str, int]
    silver_counts: dict[str, int]
    checks: list[CheckOutcome] = field(default_factory=list)
    published: bool = False

    @property
    def passed(self) -> bool:
        return not failed_critical(self.checks)


def new_batch_id(run_ts: datetime) -> str:
    """Unique per run: timestamp to the second plus a random suffix, so two runs in the same second never collide."""
    return f"batch_{run_ts:%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:8]}"


def _build_and_publish(
    source_dir: str | Path,
    published: Path,
    *,
    sql_dir: str | Path,
    extra_checks: list[DQCheck],
    batch_id: str,
    run_ts: datetime,
    metrics: dict,
) -> RunReport:
    frames = read_sources(source_dir)  # no warehouse file is touched until this succeeds

    candidate = candidate_path(published.parent)
    candidate.unlink(missing_ok=True)
    con = sqlite3.connect(candidate)
    try:
        logger.info("batch %s: loading bronze", batch_id)
        bronze_rows = load_bronze(frames, con, batch_id, run_ts.isoformat())
        logger.info("batch %s: building silver", batch_id)
        silver_counts = build_silver(con)
        logger.info("batch %s: building gold", batch_id)
        apply_gold(con, sql_dir)
        logger.info("batch %s: running data-quality checks", batch_id)
        outcomes = run_checks(con, default_checks() + extra_checks, batch_id, run_ts)
        persist_outcomes(con, outcomes)
        con.commit()
    except BaseException:
        con.close()
        if candidate.exists():
            metrics["quarantine"] = str(quarantine(candidate, batch_id))
        raise
    con.close()

    metrics["bronze_rows"] = bronze_rows
    metrics["silver"] = silver_counts
    metrics["warnings"] = [o.check_name for o in outcomes if not o.passed and o.severity == "warning"]
    report = RunReport(batch_id, bronze_rows, silver_counts, outcomes)

    failures = failed_critical(outcomes)
    if failures:
        names = ", ".join(f.check_name for f in failures)
        quarantined = quarantine(candidate, batch_id)
        metrics["quarantine"] = str(quarantined)
        error = DataQualityError(f"critical data-quality checks failed: {names}")
        error.quarantine_path = quarantined
        raise error

    publish(candidate, published)
    report.published = True
    metrics["published"] = True
    logger.info("batch %s: published to %s", batch_id, published)
    return report


def run_pipeline(
    source_dir: str | Path = DEFAULT_RAW_DIR,
    db_path: str | Path = DEFAULT_DB_PATH,
    *,
    sql_dir: str | Path = SQL_GOLD_DIR,
    extra_checks: list[DQCheck] | tuple[DQCheck, ...] = (),
    run_ts: datetime | None = None,
) -> RunReport:
    run_ts = run_ts or datetime.now(timezone.utc)
    published = Path(db_path)
    warehouse_dir = published.parent
    warehouse_dir.mkdir(parents=True, exist_ok=True)
    batch_id = new_batch_id(run_ts)
    metrics: dict = {
        "batch_id": batch_id,
        "started_at": run_ts.isoformat(),
        "source": str(source_dir),
        "published": False,
        "quarantine": None,
    }
    started = time.perf_counter()
    try:
        with build_lock(warehouse_dir):
            report = _build_and_publish(
                source_dir,
                published,
                sql_dir=sql_dir,
                extra_checks=list(extra_checks),
                batch_id=batch_id,
                run_ts=run_ts,
                metrics=metrics,
            )
        metrics.update(status="success", message="")
        return report
    except DataQualityError as exc:
        metrics.update(status="dq_failed", message=str(exc))
        logger.error("batch %s: %s", batch_id, exc)
        raise
    except BuildInProgress as exc:
        metrics.update(status="skipped_locked", message=str(exc))
        logger.error("batch %s: %s", batch_id, exc)
        raise
    except (FileNotFoundError, SchemaError) as exc:
        metrics.update(status="invalid_source", message=str(exc))
        logger.error("batch %s: invalid source: %s", batch_id, exc)
        raise
    except Exception as exc:
        metrics.update(status="error", message=f"{type(exc).__name__}: {exc}")
        logger.error("batch %s: unexpected pipeline error: %s", batch_id, exc, exc_info=True)
        raise
    finally:
        metrics["duration_seconds"] = round(time.perf_counter() - started, 3)
        append_run_log(warehouse_dir / RUN_LOG_FILENAME, metrics)
