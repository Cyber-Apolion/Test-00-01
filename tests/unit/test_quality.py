import sqlite3
from datetime import datetime, timezone

import pytest

from apolion.quality import DQCheck, DataQualityError, default_checks, failed_critical, persist_outcomes, run_checks

RUN_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def con():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE t (k INTEGER, v REAL)")
    c.executemany("INSERT INTO t VALUES (?, ?)", [(1, 1.0), (2, 2.0), (2, -1.0)])
    yield c
    c.close()


def test_invalid_severity_is_rejected():
    with pytest.raises(ValueError):
        DQCheck("x", "t", "fatal", "SELECT 0")


def test_passing_and_failing_checks_are_evaluated(con):
    checks = [
        DQCheck("no_negatives", "t", "critical", "SELECT COUNT(*) FROM t WHERE v < 0"),
        DQCheck("unique_key", "t", "critical", "SELECT COUNT(*) - COUNT(DISTINCT k) FROM t"),
        DQCheck("always_ok", "t", "warning", "SELECT 0"),
    ]
    by_name = {o.check_name: o for o in run_checks(con, checks, "b1", RUN_AT)}
    assert by_name["no_negatives"].violations == 1 and not by_name["no_negatives"].passed
    assert by_name["unique_key"].violations == 1
    assert by_name["always_ok"].passed
    assert [o.check_name for o in failed_critical(list(by_name.values()))] == ["no_negatives", "unique_key"]


def test_warning_failures_do_not_count_as_critical(con):
    outcomes = run_checks(con, [DQCheck("soft", "t", "warning", "SELECT 5")], "b1", RUN_AT)
    assert outcomes[0].passed is False
    assert failed_critical(outcomes) == []


def test_null_result_is_treated_as_zero_violations(con):
    outcomes = run_checks(con, [DQCheck("empty", "t", "critical", "SELECT NULL")], "b1", RUN_AT)
    assert outcomes[0].violations == 0 and outcomes[0].passed


def test_persisting_no_outcomes_creates_nothing(con):
    persist_outcomes(con, [])
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "dq_results" not in tables


def test_persisted_outcomes_are_queryable(con):
    outcomes = run_checks(con, [DQCheck("ok", "t", "critical", "SELECT 0")], "b9", RUN_AT)
    persist_outcomes(con, outcomes)
    assert con.execute("SELECT batch_id, passed FROM dq_results").fetchall() == [("b9", 1)]


def test_default_checks_are_well_formed_and_named_uniquely():
    checks = default_checks()
    names = [c.name for c in checks]
    assert len(names) == len(set(names))
    assert sum(c.severity == "critical" for c in checks) == 25
    assert sum(c.severity == "warning" for c in checks) == 3


def test_data_quality_error_is_a_runtime_error():
    assert issubclass(DataQualityError, RuntimeError)
