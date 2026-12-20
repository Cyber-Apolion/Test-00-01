"""Command-line entry point.

Usage (from the repository root, Windows or Linux):
    python scripts/run_pipeline.py generate            # write synthetic sources to data/raw
    python scripts/run_pipeline.py run                 # validate -> build -> quality -> publish
    python scripts/run_pipeline.py all                 # generate (if missing), then run

Exit codes:
    0  success; the new warehouse is published
    1  a critical data-quality check failed; the build is quarantined, the published warehouse is unchanged
    2  invalid or missing source data; nothing was built
    3  another run holds the build lock; nothing was touched
    4  unexpected internal error; the build is quarantined, the published warehouse is unchanged
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from apolion.bronze import SchemaError  # noqa: E402
from apolion.config import DEFAULT_DB_PATH, DEFAULT_RAW_DIR, ENTITIES  # noqa: E402
from apolion.generate import generate_sources  # noqa: E402
from apolion.pipeline import run_pipeline  # noqa: E402
from apolion.publish import BuildInProgress  # noqa: E402
from apolion.quality import DataQualityError  # noqa: E402

EXIT_OK, EXIT_DQ_FAILED, EXIT_BAD_SOURCE, EXIT_LOCKED, EXIT_INTERNAL = 0, 1, 2, 3, 4


def _sources_present(source: Path) -> bool:
    return all((source / f"{entity}.csv").exists() for entity in ENTITIES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="APOLION P00-01 pipeline")
    parser.add_argument("command", choices=["generate", "run", "all"])
    parser.add_argument("--source", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("-v", "--verbose", action="store_true", help="show pipeline progress logs")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    if args.command == "generate" or (args.command == "all" and not _sources_present(args.source)):
        manifest = generate_sources(args.source, seed=args.seed)
        print(f"generated sources in {args.source}: {manifest['row_counts']}")

    if args.command in ("run", "all"):
        try:
            report = run_pipeline(args.source, args.db)
        except DataQualityError as exc:
            print(f"FAILED (published warehouse unchanged): {exc}", file=sys.stderr)
            if exc.quarantine_path:
                print(f"failed build kept for inspection: {exc.quarantine_path}", file=sys.stderr)
            return EXIT_DQ_FAILED
        except (FileNotFoundError, SchemaError) as exc:
            print(f"INVALID SOURCE: {exc}", file=sys.stderr)
            return EXIT_BAD_SOURCE
        except BuildInProgress as exc:
            print(f"LOCKED: {exc}", file=sys.stderr)
            return EXIT_LOCKED
        except Exception as exc:  # noqa: BLE001 - last-resort boundary, the traceback is in the logs
            print(f"INTERNAL ERROR (published warehouse unchanged): {type(exc).__name__}: {exc}", file=sys.stderr)
            return EXIT_INTERNAL

        print(f"batch {report.batch_id} published -> {args.db}")
        print(f"bronze rows: {report.bronze_rows}")
        print(f"silver/rejects: {report.silver_counts}")
        for check in report.checks:
            if not check.passed:
                print(f"  [{check.severity}] {check.check_name}: {check.violations} violation(s)")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
