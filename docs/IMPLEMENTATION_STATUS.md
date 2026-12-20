# Implementation status — APOLION P00-01 (v0.3.0)

This report separates what is implemented and verified from what is pending. Each item marked "verified" was executed. Defects marked "reproduced" were first demonstrated on the previous version, and the reproduction is recorded below.

## Acceptance gates: not verified

The directive refers to "G0–G8 acceptance gates from the project specification". No specification was present in the environment, so the gates could not be read, and **no gate is claimed as passed**. Map the coverage below to G0–G8 once the specification is available.

## Environment

| Item | Finding |
|------|---------|
| Sandbox OS | Linux VM. The target is Windows 10. The code avoids OS-specific paths, and CI runs on Windows too. |
| Python | 3.13, with pandas 3.0.5 and pytest 9.1.1 (the pinned versions) |
| SQLite | 3.53.1 (standard library) |
| Not installed | DuckDB, PySpark, FastAPI, MLflow, dbt, Airflow, SQLAlchemy, coverage, ruff |
| Memory / CPU | 8 GB RAM, 2 vCPU |
| Docker | Client present, daemon not running. No image was built or verified. |
| Network | The package index is unreachable from the sandbox, so `pip install` cannot be verified here. |
| GitHub | Connected to the session as `Cyber-Apolion`. Repository `Cyber-Apolion/Test-00-01` (public) is attached, and it holds the project on `main`. The tag `v0.2.0` has not been pushed. |

## Audit of v0.2.0 — findings and resolutions

| # | Finding | Severity | Evidence | Resolution | Verified by |
|--:|---------|----------|----------|------------|-------------|
| 1 | **A failed critical check still replaced the published warehouse.** The database was rebuilt in place before the checks ran, so the last good data was destroyed by a failed run. | **Critical** | Reproduced: 296 order lines before, 0 after a run that failed. | Candidate file, atomic promotion, quarantine (ADR-014) | `test_failed_run_leaves_the_published_warehouse_untouched`, `test_failed_first_run_publishes_nothing`; mutation test M1 |
| 2 | **Money as floating point.** Drift accumulates in sums, so exact checks are unreliable. | High | Measured on 200,000 random line amounts: float sum 277383466.95000255 against an exact sum of 277383466.95. | Integer cents everywhere; exact equality checks; no tolerance (ADR-015) | `test_money_reconciles_exactly_in_integer_cents`, `test_order_amounts_are_exact_integer_cents` |
| 3 | **Silent int64 overflow risk** in quantity × price, which pandas Int64 arithmetic does not check. | High | Design review. Fixed before any test exposed it. | Line amounts computed with Python integers, bounded by `MAX_LINE_CENTS` (ADR-015) | `test_amount_above_the_bound_is_rejected_without_overflow` |
| 4 | **Money checks used a 0.01 tolerance.** This could hide a real one-cent error. | Medium | Code review of `gold_revenue_reconciles_silver` | Replaced by exact integer equality | `gold_*_exactly` checks; `test_money_reconciles_exactly_in_integer_cents` |
| 5 | **Documented minimum Python was wrong.** The README said 3.10. pandas 3.0 requires 3.11. | Medium | `importlib.metadata` of the installed pandas: `Requires-Python >=3.11` | Declared `requires-python >=3.11` (ADR-019); CI now covers 3.11 | `pyproject.toml` parsed; CI matrix |
| 6 | **Dependencies were not pinned**, so runs were not reproducible. | Medium | `requirements.txt` had no pins. | Exact pins for the validated versions | `requirements.txt` |
| 7 | **No protection against concurrent runs.** Two runs could write the same file. | High | Design review. | Exclusive lock file, exit code 3 (ADR-017) | `test_a_concurrent_run_is_refused_without_touching_anything`, `test_second_lock_is_refused_without_touching_the_first`; mutation test M3 |
| 8 | **Batch ids collided within one second.** | Low | Design review; the id had one-second resolution. | Random suffix (ADR-018) | `test_rerun_is_idempotent_and_gets_a_new_batch_id` |
| 9 | **A gold configuration error was classified as invalid source data.** | Medium | Design review: `FileNotFoundError` was mapped to exit 2. | Configuration errors raise `RuntimeError`, so they are logged as errors (ADR-013) | `test_missing_gold_directory_is_a_configuration_error_not_a_data_error` |
| 10 | **An unexpected error left no evidence.** | Medium | Design review. | Partial candidate quarantined; the run is logged with its traceback (ADR-013) | `test_unexpected_error_keeps_traceback_quarantines_build_and_keeps_published_file` |
| 11 | **No check for an empty source extract.** An empty orders file would publish an empty warehouse. | High | Design review of the check catalogue. | `bronze_<entity>_not_empty` critical checks | Re-running the finding-1 reproduction with an empty orders file fails `bronze_orders_not_empty` and the published file is kept |
| 12 | **Gold checks did not test grain or dimension reconciliation.** | Medium | Review of the check catalogue. | Added: fact grain unique, dimension row counts equal silver | `gold_fct_orders_grain_unique`, `gold_dim_*_reconciles_silver` |
| 13 | **Monolithic `layers.py`** mixed bronze, silver and rules. | Medium (maintainability) | Review of module responsibilities. | Split into `bronze`, `silver`, `rules`, `gold`, `quality`, `publish`, `runlog`, `pipeline`, `parsing` (ADR-016) | Import graph has no cycles; the full suite passes |
| 14 | **Two configuration files** (`pytest.ini` and no packaging metadata). | Low | Review. | Consolidated in `pyproject.toml` | `tomllib` parses it; `python -m pytest` uses it |
| 15 | **Dead code.** A result field was set on success but never used. | Low | Review of the new pipeline. | Removed | Mutation review; compile and unused-import scan |
| 16 | **Wrong test assertion** (26 critical checks, actual 25). | Low | Caught by running the test. | Corrected to the measured value | `test_default_checks_are_well_formed_and_named_uniquely` |

Earlier audit findings from 0.2.0 (exact IDs, strict dates, non-finite prices, contract, BOM, exit codes, run log, CI, tests) are kept and listed in CHANGELOG.md.

## Mutation testing

To check that the tests protect the guarantees rather than only exercise the code, I broke the implementation on purpose in a scratch copy and confirmed that the suite fails each time. These runs used the suite as it was before the last two test additions (110 tests). The results still show that each guarantee is detected.

| # | Mutation | Result |
|--:|----------|--------|
| M1 | Publish the candidate **before** the quality gate | 11 failed, 12 errors (the guarantee is detected) |
| M2 | Remove the `amount_out_of_range` rule | 1 failed |
| M3 | Remove the build lock | 2 failed |
| M4 | Dedupe keeps the **last** occurrence instead of the first | 2 failed |

## Competency coverage

| # | Directive area | Status | Evidence |
|---|----------------|--------|----------|
| 1 | Python data engineering | **Implemented** | 11 modules in `src/apolion/`, typed and tested |
| 2 | ETL/ELT and API ingestion | **Partial** | File ingestion with a contract. **API ingestion pending** |
| 3 | Medallion lakehouse | **Partial** | Bronze, silver and gold on SQLite. **Parquet or Delta pending** |
| 4 | SQL and dbt | **Partial** | Gold SQL. **dbt project pending** (not installed) |
| 5 | Apache Airflow | **Pending** | `run_pipeline()` is a single callable, ready to wrap |
| 6 | PySpark | **Pending** | Not installed |
| 7 | AWS or Azure | **Pending** | No cloud account or SDK |
| 8 | Machine learning | **Pending** | Not started |
| 9 | MLflow and MLOps | **Pending** | Not installed |
| 10 | FastAPI | **Pending** | Not installed |
| 11 | LLM engineering | **Pending** | No model access |
| 12 | RAG and AI agents | **Pending** | Not started |
| 13 | Docker and CI/CD | **Partial** | CI workflow for Ubuntu and Windows on Python 3.11 and 3.13, **not yet run on GitHub**. No Dockerfile (daemon not running). |
| 14 | Data quality, security and observability | **Partial** | 28 checks, atomic publication, quarantine, lock, run log, exit codes. **Alerting and access control pending.** |

## Test execution report

Command: `python -m pytest`. Python 3.13, pandas 3.0.5, pytest 9.1.1.

```
116 passed in ~5 s
```

| Module | Tests | Scope |
|--------|------:|-------|
| `tests/unit/test_parsing.py` | 44 | Exact integers, cents, strict dates, cleaning, the int64 limits |
| `tests/unit/test_silver.py` | 9 | Entity builders, exact money, price precision, overflow bound, payloads |
| `tests/unit/test_rules.py` | 4 | First-failure rule, dedupe, nullable masks, empty input |
| `tests/unit/test_publish.py` | 5 | Lock, refused second lock, lock release on failure, atomic replace, quarantine |
| `tests/unit/test_quality.py` | 8 | Severity validation, pass/fail, warnings, persistence, check catalogue |
| `tests/unit/test_source_contract.py` | 5 | BOM tolerance, extra columns, missing columns, raw text preservation |
| `tests/unit/test_runlog.py` | 3 | Missing log, round trip, serialisation |
| `tests/unit/test_generate.py` | 6 | Byte-identical output per seed, manifest matches files, zero defects, invalid rate |
| `tests/integration/test_pipeline.py` | 22 | End-to-end run, publication, quarantine, lock, rejects, exact money, schema, idempotence, run log |
| `tests/integration/test_failure_modes.py` | 3 | Unexpected errors, configuration errors, gold script errors |
| `tests/integration/test_cli.py` | 7 | Exit codes 0, 1, 2, 3 and 4, `all` behaviour, help |

### Coverage

Measured with the standard-library `trace` module, since `coverage` is not installed. The measurement counts executed statements per module. It is approximate, for two reasons:

- Module-level constants, such as the regular expressions and `config.py`, run at import time. With `trace` running in the same process as pytest, their import is not always recorded, so they show as uncovered even though the tests import them.
- The CLI runs in subprocesses, which `trace` does not follow. Its exit codes are verified by the CLI tests.

Measured per test file and combined (on the 110-test suite, before the last two test additions): **about 93% of statements** in `src/apolion`. The two guard branches that were uncovered (`persist_outcomes` with no outcomes, and `read_run_log` with no file) now have dedicated tests. Branch coverage was not measured.

## Validation runs (clean state)

| Check | Result |
|-------|--------|
| Full test suite | 116 passed |
| `python scripts/run_pipeline.py all -v` | exit 0; 5,019 bronze orders, 4,907 accepted, 112 rejected; published |
| Second run | exit 0; identical silver counts; a new batch id; two run-log records |
| Money reconciliation | `SUM(line_amount_cents)` of silver equals the gold fact and the mart exactly (737126867 cents each) |
| Quality results | 25 of 25 critical passed; 2 of 3 warnings passed (the email warning reports the 3 injected missing emails) |
| SQLite `PRAGMA integrity_check` | ok |
| Reproduction of finding 1 on the new code | 296 order lines before a failed run, 296 after. **Protected.** |
| Bad source (missing `orders.csv`) | exit 2; published file unchanged |
| Unused imports and compile, all files | 0 unused imports; all files compile |
| `pyproject.toml` and CI YAML | both parse; the CI test command runs locally |

### Scale test (200,000 orders, measured on this version)

| Metric | Value |
|--------|------:|
| Generate sources | 1.25 s |
| Full pipeline, including publication | 5.8 s |
| Peak resident memory | 330 MB (of 8 GB) |
| Published warehouse size | 50 MB |
| Result | published; all checks passed |

The pipeline is about 1.8 times slower than in version 0.2.0 (3.3 s). The cost comes from exact, per-value parsing in Python, which replaces vectorised float parsing. That is the price of exact identifiers and money, and it is well within the budget for this volume.

## Limitations

- **SQLite** is single-writer and is not suited to concurrent production loads. The lock enforces single writer for the whole pipeline.
- **Stale lock.** A run killed hard leaves `pipeline.lock` behind. Removing it is manual, and the exit message says so. Automatic stale-lock detection is pending.
- **Full refresh** rebuilds everything on each run. It does not scale to a long history and needs incremental loading.
- **Surrogate keys** from `ROW_NUMBER()` are stable only while the set of natural keys is stable.
- **Windows** behaviour is covered by the CI matrix. It was not run on a real Windows machine here. Replacing an open file fails on Windows, which is why the candidate connection is closed before promotion.
- **Parsing speed** is lower than vectorised parsing would give. Acceptable for this volume.
- **Coverage** is measured approximately, as described above. No formal lint tool ran, because ruff and flake8 are not installed.
- **No LICENSE file.** The repository has none, so reuse rights are not granted. Choosing a license is a decision for the owner.

## Pending, by priority

1. Obtain the project specification and map the work to G0–G8.
2. Decide the license.
3. Run the CI workflow on GitHub and confirm the four jobs pass. Until then, CI is not verified remotely.
4. Push the tag `v0.3.0` to the remote (not done in this session; the proxy refused pushes of tags).
5. Incremental loading with a watermark and MERGE, replacing the full refresh.
6. Automatic stale-lock detection.
7. dbt project for the gold layer, with its own tests.
8. Airflow DAG that calls `run_pipeline()`.
9. FastAPI service over the gold layer, with its own tests.
10. Dockerfile, built and run once the Docker daemon is available.
11. Parquet storage and a PySpark job for volume beyond SQLite.
12. Cloud deployment (AWS or Azure) and its infrastructure code.
13. ML model, MLflow tracking, model card and evaluation report.
14. LLM and RAG components, with an evaluation set.
15. Security controls: secret handling, access rules, dependency scanning.
16. Alerting on failed runs, built on the run log.

## Interview preparation (this project)

- **Walk me through a failed run.** The candidate is built on the side. A failed critical check quarantines it, and the published file is untouched. I reproduced the opposite behaviour in version 0.2.0, where a failed run emptied the warehouse, and that is the defect I fixed first.
- **Why integer cents?** Float sums drift. I measured it. Exact equality is only trustworthy on integers.
- **How do you know the tests protect the guarantees?** I broke the code on purpose in four places, and the suite caught each one.
- **Why a lock file and not a database lock?** SQLite is the warehouse and also the staging area, and the lock has to cover the whole build, including reading the sources. A file lock with exclusive creation is simple and works on Windows and Linux.
- **What would you do next?** Wrap `run_pipeline()` as an Airflow task, move gold into dbt with tests, add incremental MERGE with a watermark, and expose gold through FastAPI.

## Remaining competency gaps against the directive

Only the directive's areas that are not yet built or not yet verified are listed: Airflow, PySpark, cloud, ML, MLflow, FastAPI, LLM and RAG, Docker, and the partial areas in rows 2–4, 13 and 14 above. The user's existing strengths in Power BI, DAX, Power Query, dimensional modelling, KPIs and SQL are outside this assessment.
