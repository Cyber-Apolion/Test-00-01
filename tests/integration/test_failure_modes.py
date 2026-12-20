"""Failure paths of the pipeline: unexpected errors and missing inputs."""

import json
import sqlite3
from datetime import datetime, timezone

import pytest

import apolion.pipeline as pipeline_module
from apolion.layers import _parse_int
from apolion.pipeline import RUN_LOG_NAME, run_pipeline

RUN_TS = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_unexpected_error_is_logged_with_traceback_and_recorded(small_sources, tmp_path, monkeypatch, caplog):
    raw_dir, _ = small_sources

    def boom(_con):
        raise RuntimeError("simulated silver failure")

    monkeypatch.setattr(pipeline_module, "build_silver", boom)
    db = tmp_path / "wh.sqlite"
    with caplog.at_level("ERROR", logger="apolion.pipeline"):
        with pytest.raises(RuntimeError, match="simulated silver failure"):
            run_pipeline(raw_dir, db, run_ts=RUN_TS)

    assert any(r.exc_info for r in caplog.records), "unexpected errors must keep their traceback"
    record = json.loads((tmp_path / RUN_LOG_NAME).read_text(encoding="utf-8").splitlines()[-1])
    assert record["status"] == "error"
    assert "simulated silver failure" in record["message"]


def test_missing_gold_directory_fails_with_a_clear_error(small_sources, tmp_path):
    raw_dir, _ = small_sources
    empty_sql = tmp_path / "no_sql"
    empty_sql.mkdir()
    with pytest.raises(FileNotFoundError, match="no gold SQL scripts"):
        run_pipeline(raw_dir, tmp_path / "wh.sqlite", sql_dir=empty_sql, run_ts=RUN_TS)


def test_gold_script_error_propagates_and_is_logged(small_sources, tmp_path):
    raw_dir, _ = small_sources
    broken_sql = tmp_path / "sql"
    broken_sql.mkdir()
    (broken_sql / "01_bad.sql").write_text("CREATE TABLE x AS SELECT * FROM does_not_exist;", encoding="utf-8")
    db = tmp_path / "wh.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        run_pipeline(raw_dir, db, sql_dir=broken_sql, run_ts=RUN_TS)
    record = json.loads((tmp_path / RUN_LOG_NAME).read_text(encoding="utf-8").splitlines()[-1])
    assert record["status"] == "error" and "OperationalError" in record["message"]


def test_parse_int_ignores_non_text_values():
    assert _parse_int(None) is None
    assert _parse_int(12) is None
    assert _parse_int(" -12 ") == -12
