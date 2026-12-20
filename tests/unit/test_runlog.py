"""The run log: append, read back, and the empty-file case."""

from apolion.runlog import append_run_log, read_run_log


def test_missing_log_reads_as_empty(tmp_path):
    assert read_run_log(tmp_path / "never_written.jsonl") == []


def test_records_round_trip_in_order(tmp_path):
    log = tmp_path / "runs" / "pipeline_runs.jsonl"
    append_run_log(log, {"batch_id": "b1", "status": "success"})
    append_run_log(log, {"batch_id": "b2", "status": "dq_failed", "quarantine": None})
    records = read_run_log(log)
    assert [r["batch_id"] for r in records] == ["b1", "b2"]
    assert records[1]["quarantine"] is None


def test_non_json_values_are_serialised_not_dropped(tmp_path):
    from pathlib import Path

    log = tmp_path / "pipeline_runs.jsonl"
    append_run_log(log, {"batch_id": "b1", "source": Path("data/raw")})
    assert read_run_log(log)[0]["source"] == str(Path("data/raw"))
