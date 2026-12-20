"""End-to-end tests: generate sources -> bronze -> silver -> gold -> data quality."""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from apolion.layers import SchemaError
from apolion.pipeline import RUN_LOG_NAME, run_pipeline
from apolion.quality import DQCheck, DataQualityError

RUN_TS = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _rows(db, sql):
    with sqlite3.connect(db) as con:
        return con.execute(sql).fetchall()


@pytest.fixture(scope="module")
def pipeline_db(small_sources, tmp_path_factory):
    raw_dir, _ = small_sources
    db = tmp_path_factory.mktemp("wh") / "apolion.sqlite"
    report = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    return db, report


def test_pipeline_passes_all_critical_checks(pipeline_db, small_sources):
    _, report = pipeline_db
    _, manifest = small_sources
    assert report.passed
    # The only check allowed to fail is the email warning, and only when the
    # generator really injected missing emails (exact expectation, not a superset).
    expected = ["silver_customers_email_present"] if manifest["injected"]["customers"].get("missing_email_warning") else []
    not_passed = [o.check_name for o in report.checks if not o.passed]
    assert not_passed == expected
    assert all(o.severity == "warning" for o in report.checks if not o.passed)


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
            if reason != "missing_email_warning":  # warnings are kept, not rejected
                expected[(entity, reason)] = n

    actual = dict(
        _rows(db, "SELECT table_name || '|' || reject_reason, COUNT(*) FROM silver_rejects GROUP BY 1")
    )
    actual = {tuple(k.split("|")): v for k, v in actual.items()}
    assert actual == {k: v for k, v in expected.items() if v}


def test_every_source_row_is_accounted_for(pipeline_db):
    db, _ = pipeline_db
    for entity in ("customers", "products", "orders"):
        bronze = _rows(db, f"SELECT COUNT(*) FROM bronze_{entity}")[0][0]
        silver = _rows(db, f"SELECT COUNT(*) FROM silver_{entity}")[0][0]
        rejected = _rows(db, f"SELECT COUNT(*) FROM silver_rejects WHERE table_name = '{entity}'")[0][0]
        assert bronze == silver + rejected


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


def test_revenue_reconciles_from_silver_to_mart(pipeline_db):
    db, _ = pipeline_db
    mart = _rows(db, "SELECT SUM(revenue) FROM gold_mart_daily_revenue")[0][0]
    silver = _rows(db, "SELECT SUM(line_amount) FROM silver_orders")[0][0]
    assert mart == pytest.approx(silver, abs=0.01)
    assert _rows(db, "SELECT COUNT(*) FROM gold_mart_daily_revenue WHERE revenue <= 0")[0][0] == 0


def test_dq_results_are_persisted_with_batch_id(pipeline_db):
    db, report = pipeline_db
    rows = _rows(db, "SELECT DISTINCT batch_id FROM dq_results")
    assert rows == [(report.batch_id,)]
    assert _rows(db, "SELECT COUNT(*) FROM dq_results")[0][0] == len(report.checks)


def test_rerun_is_idempotent(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    first = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    counts_first = dict(first.silver_counts)
    second = run_pipeline(raw_dir, db, run_ts=RUN_TS)
    assert second.silver_counts == counts_first
    assert _rows(db, "SELECT COUNT(DISTINCT batch_id) FROM dq_results")[0][0] == 1


def test_critical_failure_raises_after_results_are_persisted(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    forced = DQCheck("forced_failure", "gold_fct_orders", "critical", "SELECT 1")
    with pytest.raises(DataQualityError, match="forced_failure"):
        run_pipeline(raw_dir, db, extra_checks=[forced], run_ts=RUN_TS)
    row = _rows(db, "SELECT passed, violations FROM dq_results WHERE check_name = 'forced_failure'")
    assert row == [(0, 1)]


def test_missing_source_file_fails_fast(small_sources, tmp_path):
    raw_dir, _ = small_sources
    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "customers.csv").write_bytes((raw_dir / "customers.csv").read_bytes())
    with pytest.raises(FileNotFoundError, match="products.csv"):
        run_pipeline(partial, tmp_path / "wh.sqlite", run_ts=RUN_TS)


def test_schema_violation_is_reported_with_the_missing_columns(small_sources, tmp_path):
    raw_dir, _ = small_sources
    broken = tmp_path / "broken"
    broken.mkdir()
    for name in ("customers.csv", "products.csv"):
        (broken / name).write_bytes((raw_dir / name).read_bytes())
    (broken / "orders.csv").write_text("order_id,customer_id\n1,1\n", encoding="utf-8")
    with pytest.raises(SchemaError, match="unit_price"):
        run_pipeline(broken, tmp_path / "wh.sqlite", run_ts=RUN_TS)


def test_bad_source_never_destroys_the_last_good_warehouse(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    before = _rows(db, "SELECT COUNT(*) FROM gold_fct_orders")[0][0]

    with pytest.raises(FileNotFoundError):
        run_pipeline(tmp_path / "does_not_exist", db, run_ts=RUN_TS)

    assert _rows(db, "SELECT COUNT(*) FROM gold_fct_orders")[0][0] == before


def test_every_run_is_logged_including_failures(small_sources, tmp_path):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    with pytest.raises(FileNotFoundError):
        run_pipeline(tmp_path / "missing", db, run_ts=RUN_TS)
    with pytest.raises(DataQualityError):
        run_pipeline(raw_dir, db, extra_checks=[DQCheck("boom", "t", "critical", "SELECT 1")], run_ts=RUN_TS)

    records = [json.loads(line) for line in (tmp_path / RUN_LOG_NAME).read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in records] == ["success", "error", "dq_failed"]
    assert records[0]["silver"]["silver_orders"] > 0
    assert "boom" in records[2]["message"]
    assert all(r["duration_seconds"] >= 0 for r in records)


def test_gold_tables_expose_the_documented_columns(pipeline_db):
    db, _ = pipeline_db
    expected = {
        "gold_dim_customer": {"customer_sk", "customer_id", "customer_name", "email", "country", "signup_date"},
        "gold_dim_product": {"product_sk", "product_id", "product_name", "category", "list_price"},
        "gold_fct_orders": {"order_id", "customer_sk", "product_sk", "order_date", "quantity", "unit_price", "line_amount"},
        "gold_mart_daily_revenue": {"order_date", "country", "category", "order_lines", "units", "revenue"},
    }
    with sqlite3.connect(db) as con:
        for table, columns in expected.items():
            actual = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            assert actual == columns, table
