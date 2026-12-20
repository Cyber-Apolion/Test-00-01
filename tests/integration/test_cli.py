"""The command-line entry point: exit codes and user-facing behaviour."""

import importlib.util
import subprocess
import sys
from pathlib import Path

from apolion.quality import DataQualityError

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "run_pipeline.py"


def _load_cli():
    spec = importlib.util.spec_from_file_location("run_pipeline_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=120)


def test_generate_then_run_exits_zero_and_publishes(tmp_path):
    src, db = tmp_path / "raw", tmp_path / "wh" / "apolion.sqlite"
    assert _run("generate", "--source", str(src), "--seed", "3").returncode == 0
    run = _run("run", "--source", str(src), "--db", str(db))
    assert run.returncode == 0, run.stderr
    assert "published" in run.stdout and db.exists()


def test_all_generates_only_when_sources_are_missing(tmp_path):
    src, db = tmp_path / "raw", tmp_path / "wh.sqlite"
    first = _run("all", "--source", str(src), "--db", str(db))
    assert first.returncode == 0, first.stderr
    assert "generated sources" in first.stdout
    second = _run("all", "--source", str(src), "--db", str(db))
    assert second.returncode == 0, second.stderr
    assert "generated sources" not in second.stdout


def test_missing_source_exits_two_with_a_clear_message(tmp_path):
    result = _run("run", "--source", str(tmp_path / "nope"), "--db", str(tmp_path / "wh.sqlite"))
    assert result.returncode == 2
    assert "INVALID SOURCE" in result.stderr and "customers.csv" in result.stderr
    assert "Traceback" not in result.stderr


def test_a_held_lock_exits_three_and_leaves_the_lock_alone(tmp_path):
    src, db = tmp_path / "raw", tmp_path / "wh.sqlite"
    _run("generate", "--source", str(src))
    lock = tmp_path / "pipeline.lock"
    lock.write_text("999", encoding="ascii")
    result = _run("run", "--source", str(src), "--db", str(db))
    assert result.returncode == 3, result.stderr
    assert "LOCKED" in result.stderr
    assert lock.exists()


def test_critical_failure_exits_one_and_reports_the_quarantine(monkeypatch, tmp_path, capsys):
    cli = _load_cli()
    error = DataQualityError("critical data-quality checks failed: forced")
    error.quarantine_path = tmp_path / "quarantine" / "apolion.batch.sqlite"

    def failing_pipeline(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(cli, "run_pipeline", failing_pipeline)
    code = cli.main(["run", "--source", str(tmp_path), "--db", str(tmp_path / "wh.sqlite")])
    assert code == cli.EXIT_DQ_FAILED == 1
    err = capsys.readouterr().err
    assert "forced" in err and "published warehouse unchanged" in err and "apolion.batch.sqlite" in err


def test_unexpected_error_exits_four_without_a_traceback_on_stdout(monkeypatch, tmp_path, capsys):
    cli = _load_cli()

    def broken(*_args, **_kwargs):
        raise ValueError("unexpected")

    monkeypatch.setattr(cli, "run_pipeline", broken)
    code = cli.main(["run", "--source", str(tmp_path), "--db", str(tmp_path / "wh.sqlite")])
    assert code == cli.EXIT_INTERNAL == 4
    assert "ValueError: unexpected" in capsys.readouterr().err


def test_help_lists_commands():
    result = _run("--help")
    assert result.returncode == 0
    assert "generate" in result.stdout and "run" in result.stdout
