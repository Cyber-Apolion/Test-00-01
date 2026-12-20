"""End-to-end tests: sources -> bronze -> silver -> gold -> quality -> atomic publication."""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from apolion.bronze import SchemaError
from apolion.config import CANDIDATE_FILENAME, QUARANTINE_DIRNAME, RUN_LOG_FILENAME
from apolion.pipeline import run_pipeline
from apolion.quality import DQCheck, DataQualityError
from apolion.runlog import read_run_log

RUN_TS = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _rows(db, sql):
    with sqlite3.connect(db) as con:
        return con.execute(sql).fetchall()


def _forced_failure() -> DQCheck:
    return DQCheck("forced_failure", "gold_fct_orders", "critical", "SELECT 1")


@pytest.fixture(scope="module")
def pipeline_db(small_sources, tmp_path_factory):
    raw_dir, _ = small_sources
    db = tmp_path_factory.mktemp("wh") / "apolion.sqlite"
    report = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    return db, report


# --- a successful run ---------------------------------------------------------------
def test_successful_run_is_published_and_has_no_critical_failures(pipeline_db, small_sources):
    db, report = pipeline_db
    _, manifest = small_sources
    assert report.passed and report.published
    expected_failing = ["silver_customers_email_present"] if manifest["injected"]["customers"].get("missing_email_warning") else []
    not_passed = [o.check_name for o in report.checks if not o.passed]
    assert not_passed == expected_failing
    assert all(o.severity == "warning" for o in report.checks if not o.passed)


def test_candidate_file_does_not_survive_a_successful_run(pipeline_db):
    db, _ = pipeline_db
    assert not (db.parent / CANDIDATE_FILENAME).exists()


def test_bronze_is_a_faithful_copy_of_sources(pipeline_db, small_sources):
    db, report = pipeline_db
    _, manifest = small_sources
    assert report.bronze_rows == manifest["row_counts"]
    for entity, n in manifest["row_counts"].items():
        assert _rows(db, f"SELECT COUNT(*) FROM bronze_{entity}")[0][0] == n


def test_silver_rejects_exactly_the_injected_defects(pipeline_db, small_sources):
    db, _ = pipeline_db
    _, manifest = small_sources
    expected = {}
    for entity, counts in manifest["injected"].items():
        for reason, n in counts.items():
            if reason != "missing_email_warning" and n:  # warnings are kept, not rejected
                expected[(entity, reason)] = n
    actual = {
        tuple(row[0].split("|")): row[1]
        for row in _rows(db, "SELECT table_name || '|' || reject_reason, COUNT(*) FROM silver_rejects GROUP BY 1")
    }
    assert actual == expected


def test_every_source_row_is_accounted_for(pipeline_db):
    db, _ = pipeline_db
    for entity in ("customers", "products", "orders"):
        bronze = _rows(db, f"SELECT COUNT(*) FROM bronze_{entity}")[0][0]
        silver = _rows(db, f"SELECT COUNT(*) FROM silver_{entity}")[0][0]
        rejected = _rows(db, f"SELECT COUNT(*) FROM silver_rejects WHERE table_name = '{entity}'")[0][0]
        assert bronze == silver + rejected


def test_money_reconciles_exactly_in_integer_cents(pipeline_db):
    db, _ = pipeline_db
    silver = _rows(db, "SELECT SUM(line_amount_cents) FROM silver_orders")[0][0]
    fact = _rows(db, "SELECT SUM(line_amount_cents) FROM gold_fct_orders")[0][0]
    mart = _rows(db, "SELECT SUM(revenue_cents) FROM gold_mart_daily_revenue")[0][0]
    assert isinstance(silver, int)
    assert silver == fact == mart  # exact equality, no tolerance
    assert _rows(db, "SELECT COUNT(*) FROM silver_orders WHERE line_amount_cents <> quantity * unit_price_cents")[0][0] == 0


def test_revenue_presentation_column_matches_cents(pipeline_db):
    db, _ = pipeline_db
    rows = _rows(db, "SELECT revenue_cents, revenue FROM gold_mart_daily_revenue")
    assert all(abs(revenue - cents / 100.0) < 1e-9 for cents, revenue in rows)


def test_missing_emails_are_flagged_as_warnings(pipeline_db, small_sources):
    db, _ = pipeline_db
    _, manifest = small_sources
    warn = _rows(db, "SELECT violations FROM dq_results WHERE check_name = 'silver_customers_email_present'")
    assert warn[0][0] == manifest["injected"]["customers"].get("missing_email_warning", 0)


def test_gold_star_schema_is_populated_and_keyed(pipeline_db):
    db, _ = pipeline_db
    assert _rows(db, "SELECT COUNT(*) FROM gold_fct_orders")[0][0] == _rows(db, "SELECT COUNT(*) FROM silver_orders")[0][0]
    assert _rows(db, "SELECT COUNT(*) - COUNT(DISTINCT customer_sk) FROM gold_dim_customer")[0][0] == 0
    assert _rows(db, "SELECT COUNT(*) FROM gold_fct_orders WHERE customer_sk IS NULL OR product_sk IS NULL")[0][0] == 0


def test_gold_tables_expose_the_documented_columns(pipeline_db):
    db, _ = pipeline_db
    expected = {
        "gold_dim_customer": {"customer_sk", "customer_id", "customer_name", "email", "country", "signup_date"},
        "gold_dim_product": {"product_sk", "product_id", "product_name", "category", "list_price_cents"},
        "gold_fct_orders": {"order_id", "customer_sk", "product_sk", "order_date", "quantity", "unit_price_cents", "line_amount_cents"},
        "gold_mart_daily_revenue": {"order_date", "country", "category", "order_lines", "units", "revenue_cents", "revenue"},
    }
    with sqlite3.connect(db) as con:
        for table, columns in expected.items():
            assert {row[1] for row in con.execute(f"PRAGMA table_info({table})")} == columns, table


def test_dq_results_are_persisted_with_batch_id(pipeline_db):
    db, report = pipeline_db
    assert _rows(db, "SELECT DISTINCT batch_id FROM dq_results") == [(report.batch_id,)]
    assert _rows(db, "SELECT COUNT(*) FROM dq_results")[0][0] == len(report.checks)


def test_rerun_is_idempotent_and_gets_a_new_batch_id(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    first = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    second = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    assert second.silver_counts == first.silver_counts
    assert first.batch_id != second.batch_id  # same timestamp, different batch


def test_run_log_records_a_published_success(pipeline_db):
    db, report = pipeline_db
    record = read_run_log(db.parent / RUN_LOG_FILENAME)[-1]
    assert record["status"] == "success" and record["published"] is True
    assert record["batch_id"] == report.batch_id and record["quarantine"] is None


# --- a failed run must never replace the published warehouse ------------------------
def test_failed_run_leaves_the_published_warehouse_untouched(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    before = (db.read_bytes(), _rows(db, "SELECT COUNT(*) FROM gold_fct_orders")[0][0])

    with pytest.raises(DataQualityError):
        run_pipeline(raw_dir, db, extra_checks=[_forced_failure()], run_ts=RUN_TS)

    assert db.read_bytes() == before[0], "a failed build must not change the published file"
    assert _rows(db, "SELECT COUNT(*) FROM gold_fct_orders")[0][0] == before[1]
    assert not (tmp_path / CANDIDATE_FILENAME).exists()


def test_failed_build_is_quarantined_for_inspection(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    with pytest.raises(DataQualityError) as exc:
        run_pipeline(raw_dir, db, extra_checks=[_forced_failure()], run_ts=RUN_TS)
    quarantined = exc.value.quarantine_path
    assert quarantined.parent.name == QUARANTINE_DIRNAME and quarantined.exists()
    # the quarantined build keeps the failing check's evidence
    assert _rows(quarantined, "SELECT passed, violations FROM dq_results WHERE check_name = 'forced_failure'") == [(0, 1)]


def test_failed_first_run_publishes_nothing(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    with pytest.raises(DataQualityError):
        run_pipeline(raw_dir, db, extra_checks=[_forced_failure()], run_ts=RUN_TS)
    assert not db.exists()


def test_failed_run_is_logged_with_quarantine_path(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    with pytest.raises(DataQualityError):
        run_pipeline(raw_dir, db, extra_checks=[_forced_failure()], run_ts=RUN_TS)
    record = read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]
    assert record["status"] == "dq_failed" and record["published"] is False
    assert "forced_failure" in record["message"] and record["quarantine"]


# --- invalid inputs and concurrency ---------------------------------------------------
def test_bad_source_never_destroys_the_last_good_warehouse(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    before = db.read_bytes()
    with pytest.raises(FileNotFoundError):
        run_pipeline(tmp_path / "does_not_exist", db, run_ts=RUN_TS)
    assert db.read_bytes() == before


def test_schema_violation_is_reported_with_the_missing_columns(small_sources, tmp_path):
    raw_dir, _ = small_sources
    broken = tmp_path / "broken"
    broken.mkdir()
    for name in ("customers.csv", "products.csv"):
        (broken / name).write_bytes((raw_dir / name).read_bytes())
    (broken / "orders.csv").write_text("order_id,customer_id\n1,1\n", encoding="utf-8")
    with pytest.raises(SchemaError, match="unit_price"):
        run_pipeline(broken, tmp_path / "wh.sqlite", run_ts=RUN_TS)
    assert read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]["status"] == "invalid_source"


def test_missing_source_file_fails_fast_and_names_the_file(small_sources, tmp_path):
    raw_dir, _ = small_sources
    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "customers.csv").write_bytes((raw_dir / "customers.csv").read_bytes())
    with pytest.raises(FileNotFoundError, match="products.csv"):
        run_pipeline(partial, tmp_path / "wh.sqlite", run_ts=RUN_TS)


def test_a_concurrent_run_is_refused_without_touching_anything(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    before = db.read_bytes()
    (tmp_path / "pipeline.lock").write_text("12345", encoding="ascii")  # simulate an active run
    from apolion.publish import BuildInProgress

    with pytest.raises(BuildInProgress):
        run_pipeline(raw_dir, db, run_ts=RUN_TS)
    assert db.read_bytes() == before
    assert (tmp_path / "pipeline.lock").exists(), "the other run's lock must survive"
    assert read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]["status"] == "skipped_locked"


def test_every_run_outcome_is_logged_exactly_once(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    with pytest.raises(FileNotFoundError):
        run_pipeline(tmp_path / "missing", db, run_ts=RUN_TS)
    with pytest.raises(DataQualityError):
        run_pipeline(raw_dir, db, extra_checks=[_forced_failure()], run_ts=RUN_TS)
    records = read_run_log(tmp_path / RUN_LOG_FILENAME)
    assert [r["status"] for r in records] == ["success", "invalid_source", "dq_failed"]
    assert all(r["duration_seconds"] >= 0 for r in records)
    json.dumps(records)  # every record is serialisable
