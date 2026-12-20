# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

## [0.3.0] — atomic publication, exact money, modular architecture

### Fixed (defects found by audit and reproduced first)
- **Critical:** a failed critical check still replaced the published warehouse, so a failed run emptied it (296 order lines became 0). Builds are now written to a candidate file, and only a passing build is published, in one atomic replace. A failed build is quarantined (ADR-014).
- **Money as floating point:** amounts drifted in sums (measured on 200,000 lines). Money is now integer cents everywhere, with exact equality checks and no tolerance (ADR-015).
- **Possible silent int64 overflow** in quantity × price. Line amounts are now computed with Python integers and bounded (`MAX_LINE_CENTS`) (ADR-015).
- **Price precision:** a price with more than two decimals was accepted. It is now rejected, never rounded.
- **Documented minimum Python was 3.10.** pandas 3.0 requires 3.11. Corrected and declared in `pyproject.toml` (ADR-019).
- **Dependencies were unpinned.** `requirements.txt` now pins the tested versions.
- **Batch ids could collide** within one second. They now carry a random suffix (ADR-018).
- **A configuration error was reported as invalid source data.** Each failure class has its own status and exit code (ADR-013).
- **Tolerance-based money checks** (0.01) replaced with exact equality.
- **Dead code:** an unused result field was removed; `pytest.ini` was consolidated into `pyproject.toml`.

### Added
- Concurrency control: an exclusive build lock, with exit code 3 and no side effects for a refused run (ADR-017).
- Atomic publication and quarantine of failed builds (ADR-014).
- Quality checks: non-empty bronze per entity, fact grain uniqueness, dimension reconciliation, exact money reconciliation, amount consistency and bound. Now 28 checks: 25 critical and 3 warnings.
- Exit code 4 for unexpected internal errors.
- Run log statuses: `success`, `dq_failed`, `invalid_source`, `skipped_locked`, `error`, plus `published` and `quarantine` fields.
- Module split by responsibility: `bronze`, `silver`, `rules`, `gold`, `quality`, `publish`, `runlog`, `pipeline`, `parsing` (ADR-016). `layers.py` removed.
- CI matrix now covers Python 3.11 and 3.13 on Ubuntu and Windows.
- Tests: 116 in total, up from 62. Includes a failed-run guarantee test, lock tests, exact-money tests, overflow and precision tests, and failure-class tests.

### Changed
- Gold tables use `unit_price_cents`, `list_price_cents`, `line_amount_cents` and `revenue_cents`. `revenue` is kept as a display value.
- The run log records `published` and `quarantine` for every run.
- The README and the architecture document were rewritten to describe the publication protocol.

### Verified
- Mutation tests: removing the quality gate before publication, removing the amount bound, changing dedupe to keep the last occurrence, and removing the lock each make the suite fail.
- Reproduction of the destructive failure on the new code: the published warehouse is unchanged.
- 200,000 orders in 5.8 s, with 330 MB peak memory.
- GitHub Actions CI: 4 of 4 jobs passed (Ubuntu and Windows, Python 3.11 and 3.13) on commit 236edcd.

## [0.2.0] — audit and hardening

### Fixed
- Identifiers were parsed through float, which corrupted integers above 2^53. They are now parsed exactly into Int64, and out-of-range values are rejected.
- Non-positive identifiers (customers, products, orders) were accepted. They are now rejected with `non_positive_*_id`.
- Dates were coerced leniently (`2025-1-1` was accepted). Dates must now match `YYYY-MM-DD`.
- Infinite decimal values were accepted as prices. Only finite values are valid now.
- The previous warehouse was deleted before the sources were validated. Sources are now validated first, so a bad extract never destroys the last good build.
- A missing column surfaced as a `KeyError` deep in the pipeline. It is now a `SchemaError` that names the missing columns.
- The CLI printed a traceback for an expected, user-correctable problem. It now prints a message and exits with code 2.
- The CLI `all` command checked only `orders.csv` before skipping generation. It now checks all three extracts.
- Missing names and invalid signup dates were stored silently. They are now warning-level quality checks.

### Added
- Source data contract (`config.SOURCE_SCHEMA`) with extra columns preserved in bronze.
- BOM-tolerant reading (`utf-8-sig`) for extracts saved by Windows tools.
- Operational run log `warehouse/pipeline_runs.jsonl`, with one record per run: success, `dq_failed` or `error`.
- Logging through the `apolion.pipeline` logger. Verbose mode with `-v`.
- CLI exit codes: 0 success, 1 critical DQ failure, 2 invalid source.
- GitHub Actions workflow running tests and the pipeline on Ubuntu and Windows (written and replayed locally; not yet executed on GitHub).
- Tests: 62 in total, up from 31. Added exactness, strict date and contract tests, failure-mode tests, and CLI exit-code tests.
- Gold-table schema test and a test that bad sources never destroy the last good warehouse.

### Changed
- Quality checks: 18 in total (15 critical, 3 warning), up from 16.
- The README no longer claims Power BI connectivity, which was not verified.

## [0.1.0] — first working vertical slice

- Deterministic synthetic source generator with an injected-defect manifest.
- Bronze, silver and gold layers on SQLite. Gold dimensional model in SQL.
- SQL data-quality checks with severities and persisted results.
- Full-refresh pipeline and command-line entry point.
- 31 automated tests.
