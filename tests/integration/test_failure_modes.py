"""Failure paths: unexpected errors, configuration errors and their effect on the warehouse."""

import sqlite3
from datetime import datetime, timezone

import pytest

import apolion.pipeline as pipeline_module
from apolion.config import CANDIDATE_FILENAME, QUARANTINE_DIRNAME, RUN_LOG_FILENAME
from apolion.pipeline import run_pipeline
from apolion.runlog import read_run_log

RUN_TS = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_unexpected_error_keeps_traceback_quarantines_build_and_keeps_published_file(small_sources, tmp_path, monkeypatch, caplog):
    raw_dir, _ = small_sources
    db = tmp_path / "wh.sqlite"
    run_pipeline(raw_dir, db, run_ts=RUN_TS)
    before = db.read_bytes()

    def boom(_con):
        raise RuntimeError("simulated silver failure")

    monkeypatch.setattr(pipeline_module, "build_silver", boom)
    with caplog.at_level("ERROR", logger="apolion.pipeline"):
        with pytest.raises(RuntimeError, match="simulated silver failure"):
            run_pipeline(raw_dir, db, run_ts=RUN_TS)

    assert any(r.exc_info for r in caplog.records), "unexpected errors must keep their traceback"
    assert db.read_bytes() == before
    assert not (tmp_path / CANDIDATE_FILENAME).exists()
    assert list((tmp_path / QUARANTINE_DIRNAME).glob("*.sqlite")), "the half-built candidate is kept for diagnosis"
    record = read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]
    assert record["status"] == "error" and record["published"] is False
    assert "simulated silver failure" in record["message"]


def test_missing_gold_directory_is_a_configuration_error_not_a_data_error(small_sources, tmp_path):
    raw_dir, _ = small_sources
    empty_sql = tmp_path / "no_sql"
    empty_sql.mkdir()
    with pytest.raises(RuntimeError, match="no gold SQL scripts"):
        run_pipeline(raw_dir, tmp_path / "wh.sqlite", sql_dir=empty_sql, run_ts=RUN_TS)
    assert read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]["status"] == "error"


def test_gold_script_error_propagates_and_is_quarantined(small_sources, tmp_path):
    raw_dir, _ = small_sources
    broken_sql = tmp_path / "sql"
    broken_sql.mkdir()
    (broken_sql / "01_bad.sql").write_text("CREATE TABLE x AS SELECT * FROM does_not_exist;", encoding="utf-8")
    db = tmp_path / "wh.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        run_pipeline(raw_dir, db, sql_dir=broken_sql, run_ts=RUN_TS)
    assert not db.exists()
    assert list((tmp_path / QUARANTINE_DIRNAME).glob("*.sqlite"))
    record = read_run_log(tmp_path / RUN_LOG_FILENAME)[-1]
    assert record["status"] == "error" and "OperationalError" in record["message"]
