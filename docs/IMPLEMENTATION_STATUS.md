# Implementation status — APOLION P00-01 (v0.2.0)

This report separates what is implemented and verified from what is pending.
Each "implemented" item was executed, not assumed.

## Acceptance gates: not verified

The directive refers to "G0–G8 acceptance gates from the project specification".
No specification was present in the environment, so the gates could not be read
and **no gate is claimed as passed**. The coverage table below is organised by the
directive's 14 competency areas. Map it to G0–G8 once the specification is provided.

## Environment

| Item | Finding |
|------|---------|
| Sandbox OS | Linux VM. The target is Windows 10, so the code avoids OS-specific paths, and CI runs on Windows as well. |
| Python | 3.13 with pandas 3.0.5, pytest 9.1.1 |
| SQLite | 3.53.1 (standard library) |
| Not installed | DuckDB, PySpark, FastAPI, MLflow, dbt, Airflow, SQLAlchemy, coverage, ruff |
| Memory / CPU | 8 GB RAM, 2 vCPU |
| Docker | Client present, but the daemon is not running, so no image was built or verified |
| Package installs | Refused in this session. The CI workflow runs on GitHub, so it is not affected. |

## Audit of v0.1.0 and what was fixed

| # | Defect or gap found | Severity | Resolution | Test |
|--:|---------------------|----------|------------|------|
| 1 | IDs parsed through float: `9999999999999999999` became `1.0000000000000002e+19`. Silent corruption. | High | Exact integer parsing into Int64, with int64 range check (ADR-011) | `test_to_int_keeps_full_precision_for_large_identifiers`, `test_to_int_rejects_out_of_range_and_non_plain_integers` |
| 2 | Non-positive IDs (`-5`, `0`) accepted into silver | High | `non_positive_*_id` rules | `test_non_positive_identifiers_are_rejected_not_accepted` |
| 3 | Non-strict dates accepted (`2025-1-1`) | Medium | Strict `YYYY-MM-DD` regex before parsing | `test_to_date_is_strict_iso` |
| 4 | Infinite price accepted | Medium | Only finite decimals are valid | `test_infinite_price_is_an_invalid_list_price` |
| 5 | Previous warehouse deleted before sources were validated | High | Validate first, then replace (ADR-009) | `test_bad_source_never_destroys_the_last_good_warehouse` |
| 6 | Missing column surfaced as an obscure `KeyError` | Medium | Data contract with `SchemaError` naming the columns (ADR-009) | `test_schema_violation_is_reported_with_the_missing_columns`, `test_missing_required_column_raises_schema_error` |
| 7 | CLI printed a traceback for a missing source | Medium | Exit code 2 and a clear message (ADR-013) | `test_missing_source_exits_two_with_a_clear_message` |
| 8 | CLI `all` checked only `orders.csv` | Low | Checks all three extracts | `test_all_generates_only_when_sources_are_missing` |
| 9 | Missing names and invalid signup dates stored silently | Medium | Warning-level DQ checks | `test_missing_optional_customer_fields_are_kept_as_warnings_not_rejects` |
| 10 | No run history; failed runs left no trace | Medium | `pipeline_runs.jsonl` written in `finally` (ADR-010) | `test_every_run_is_logged_including_failures` |
| 11 | BOM handling relied on pandas default behaviour | Low | Explicit `utf-8-sig` (ADR-012) | `test_utf8_bom_from_windows_tools_is_tolerated` |
| 12 | Unexpected-error and gold-script failure paths were untested | Medium | Tests added; traceback kept only for unexpected errors (ADR-013) | `test_unexpected_error_is_logged_with_traceback_and_recorded`, `test_gold_script_error_propagates_and_is_logged` |
| 13 | Weak test assertions (one with `or True`, one that accepted any combination of checks) | Medium | Replaced with exact expectations | `test_orders_each_rule_fires_with_its_own_reason_and_line_amount`, `test_pipeline_passes_all_critical_checks` |
| 14 | README claimed Power BI connectivity, which was not verified | Low | Claim removed | — |
| 15 | No CI definition, no changelog, no lineage of decisions for the above | Low | CI workflow, CHANGELOG, ADRs 009–013 | — |

Two failures appeared while the fixes were being made. One was a test that assumed the
old behaviour, and it was updated to the new contract. The other was a real pipeline
defect: a missing source made the CLI print a full traceback, and the fix is in
`pipeline.py` (ADR-013). Separately, one assertion was tightened after it turned out
to accept any combination of checks.

## Competency coverage

| # | Directive area | Status | Evidence |
|---|----------------|--------|----------|
| 1 | Python data engineering | **Implemented** | `src/apolion/` (769 lines), typed and tested |
| 2 | ETL/ELT and API ingestion | **Partial** | File ingestion with a contract implemented. **API ingestion pending** |
| 3 | Medallion lakehouse | **Partial** | Bronze, silver and gold on SQLite. **Parquet or Delta storage pending** |
| 4 | SQL and dbt | **Partial** | Gold SQL implemented. **dbt project pending** (not installed) |
| 5 | Apache Airflow | **Pending** | `run_pipeline()` is a single callable, ready to wrap |
| 6 | PySpark | **Pending** | Not installed |
| 7 | AWS or Azure | **Pending** | No cloud account or SDK |
| 8 | Machine learning | **Pending** | Not started |
| 9 | MLflow and MLOps | **Pending** | MLflow not installed |
| 10 | FastAPI | **Pending** | FastAPI not installed |
| 11 | LLM engineering | **Pending** | No model access |
| 12 | RAG and AI agents | **Pending** | Not started |
| 13 | Docker and CI/CD | **Partial** | CI workflow written and its commands replayed locally. **Not executed on GitHub. No Dockerfile**, because the daemon is not running and nothing containerised was verified |
| 14 | Data quality, security and observability | **Partial** | 18 checks, reject lineage, batch ids, run log and exit codes implemented. **Security controls and alerting pending** |

## Test execution report

Command: `python -m pytest`. Python 3.13, pandas 3.0.5.

```
62 passed in ~4 s
```

| Module | Tests | Scope |
|--------|------:|-------|
| `tests/unit/test_casting.py` | 13 | Exact integer parsing, finite decimals, strict dates, non-positive keys, invalid optional fields |
| `tests/unit/test_layers.py` | 9 | Casting basics, first-failing-rule labelling, keep-first dedupe, every order rule, line amount |
| `tests/unit/test_quality.py` | 5 | Severity validation, pass/fail evaluation, warnings non-blocking, NULL results |
| `tests/unit/test_generate.py` | 6 | Byte-identical output per seed, manifest matches files, zero defects, invalid rate |
| `tests/unit/test_source_contract.py` | 5 | BOM tolerance, extra columns, missing columns, text preservation, all-entities check |
| `tests/integration/test_pipeline.py` | 15 | End-to-end run, bronze fidelity, exact rejects, row conservation, warnings, gold keys and columns, revenue reconciliation, DQ persistence, idempotence, critical failure, safe refresh, run log |
| `tests/integration/test_failure_modes.py` | 4 | Unexpected error traceback and record, missing gold directory, gold SQL error, non-text input |
| `tests/integration/test_cli.py` | 5 | Exit 0 and 2, `all` generates only when needed, exit 1 on DQ failure, help |

### Line coverage of `src/apolion`

Measured with the standard-library `trace` module, since `coverage` is not installed.
This counts executed lines, not branches. The CLI runs in subprocesses in the tests,
so `trace` does not count its lines; those paths are verified by the exit-code tests.

| Module | Lines | Missed | Coverage |
|--------|------:|-------:|---------:|
| `generate.py` | 144 | 0 | 100% |
| `layers.py` | 281 | 0 | 100% |
| `pipeline.py` | 134 | 0 | 100% |
| `quality.py` | 182 | 0 | 100% |

### Validation runs (clean state)

| Check | Result |
|-------|--------|
| Full test suite from a clean state | 62 passed |
| `python scripts/run_pipeline.py all -v` | exit 0; 5,019 bronze orders, 4,907 accepted, 112 rejected |
| Second run on the same input | exit 0; identical silver counts; two run-log records |
| SQLite `PRAGMA integrity_check` | ok |
| Orphan gold facts (fact to dimension) | 0 |
| Data-quality results | 15 of 15 critical passed; 2 of 3 warnings passed (the email warning reports 3 missing emails, as injected) |
| Bad source (missing `orders.csv`) | exit 2; warehouse file hash unchanged |
| CI commands replayed in a clean copy | 62 passed; pipeline exit 0 |
| Unused imports and compile check, all files | 0 unused imports; all files compile |

### Scale test (200,000 orders, measured)

| Metric | Value |
|--------|------:|
| Generate sources | 1.0 s |
| Full pipeline (bronze, silver, gold, DQ) | 3.3 s |
| Peak resident memory | 317 MB (of 8 GB) |
| Warehouse size | 50 MB |
| Result | all critical checks passed; 3,938 order rejects, all accounted for |

## Limitations

- **SQLite** is single-writer and not suited to concurrent production loads.
- **Full refresh** rewrites everything on each run. It does not scale to a long history and needs incremental loading.
- **Surrogate keys** from `ROW_NUMBER()` are stable only while the set of natural keys is stable. A production build would persist them.
- **Batch identifiers** have one-second resolution. Two runs started in the same second share an id. The warehouse is rebuilt each run, so this does not collide in the database, but the run log can show two records with the same id.
- **Windows** behaviour is covered by the CI matrix, but it was not run on a real Windows machine here. Deleting an open database file fails on Windows if another process holds it.
- **Integer identifiers** that are not plain integers are reported under a `null_*` reason, because they are treated as missing, not as a dedicated reason code.
- **No formal lint tool** was run. Only the unused-import scan and the compile check were done, because ruff and flake8 are not installed.
- **Gold revenue** is not rounded, so totals reconcile exactly. Presentation rounding belongs in the BI layer.

## Pending, by priority

1. Obtain the project specification and map the work to G0–G8.
2. Incremental loading with a watermark and MERGE, replacing the full refresh.
3. dbt project for the gold layer, with its own tests.
4. Airflow DAG that calls `run_pipeline()`.
5. FastAPI service over the gold layer, with its own tests.
6. Dockerfile, built and run once the Docker daemon is available.
7. Parquet storage and a PySpark job for volume beyond SQLite.
8. Cloud deployment (AWS or Azure) and its infrastructure code.
9. ML model, MLflow tracking, model card and evaluation report.
10. LLM and RAG components, with an evaluation set.
11. Security controls: secret handling, access rules, and dependency scanning.
12. Alerting on failed runs, built on the run log.

## Interview preparation (this project)

- **Why SQLite?** It was the only option that needed no install in this environment. The SQL is portable to DuckDB or a cloud warehouse, and I can explain the trade-off (ADR-001).
- **How do you know no data is lost?** Bronze equals silver plus rejects, checked per entity as a critical gate. Rejects keep the raw payload.
- **What did you find when you audited it?** The most serious finding was silent corruption of large identifiers through float parsing. The second was that a bad extract destroyed the last good warehouse. Both are fixed, and both have tests that would have failed before the fix.
- **Why validate before replacing the warehouse?** Because a failed run should never leave you with less data than the run before it (ADR-009).
- **How do you test a pipeline?** The generator injects known defects and returns a manifest, so the tests assert that the pipeline rejects exactly those rows.
- **What would you do next?** Wrap `run_pipeline()` as an Airflow task, move gold into dbt with tests, add incremental MERGE with a watermark, and expose gold through FastAPI.

## Remaining competency gaps against the directive

Only the directive's areas that are not yet built or not yet verified are listed:
Airflow, PySpark, cloud, ML, MLflow, FastAPI, LLM and RAG, Docker, and the partial areas
in rows 2–4, 13 and 14 above. The user's existing strengths in Power BI, DAX, Power Query,
dimensional modelling, KPIs and SQL are outside this assessment.
