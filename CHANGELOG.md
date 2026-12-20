# Changelog

All notable changes to this project. Versions follow [Semantic Versioning](https://semver.org/).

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
