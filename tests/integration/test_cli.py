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


def test_generate_then_run_exits_zero(tmp_path):
    src, db = tmp_path / "raw", tmp_path / "wh" / "apolion.sqlite"
    gen = _run("generate", "--source", str(src), "--seed", "3")
    assert gen.returncode == 0, gen.stderr
    run = _run("run", "--source", str(src), "--db", str(db))
    assert run.returncode == 0, run.stderr
    assert "OK" in run.stdout and db.exists()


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


def test_critical_failure_exits_one(monkeypatch, tmp_path, capsys):
    cli = _load_cli()

    def failing_pipeline(*_args, **_kwargs):
        raise DataQualityError("critical data-quality checks failed: forced")

    monkeypatch.setattr(cli, "run_pipeline", failing_pipeline)
    code = cli.main(["run", "--source", str(tmp_path), "--db", str(tmp_path / "wh.sqlite")])
    assert code == cli.EXIT_DQ_FAILED == 1
    assert "forced" in capsys.readouterr().err


def test_help_lists_commands():
    result = _run("--help")
    assert result.returncode == 0
    assert "generate" in result.stdout and "run" in result.stdout
