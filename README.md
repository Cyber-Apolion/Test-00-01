# APOLION P00-01 — Lightweight Medallion Data Platform

A local, reproducible data platform. It ingests source extracts, applies a bronze → silver → gold medallion design, enforces data-quality gates and publishes a dimensional model that a BI tool or SQL client can query.

It runs on Windows 10 or Linux with **Python 3.11+**, `pandas` and `pytest`. It has no paid services and no network dependency.

- Architecture and decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- What is implemented, what is pending, and what was verified: [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md)
- Version history: [CHANGELOG.md](CHANGELOG.md)

## Quick start

From the repository root, in PowerShell (Windows) or a shell (Linux):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

python scripts/run_pipeline.py all      # generate synthetic sources if missing, then build and publish
python -m pytest                        # full test suite
```

Other commands:

```bash
python scripts/run_pipeline.py generate --seed 7   # regenerate the sources with another seed
python scripts/run_pipeline.py run -v              # build and publish, with progress logs
```

## How a run works

1. **Lock.** Only one run may build at a time. A second run exits with code 3 and touches nothing.
2. **Validate.** Every source is checked against its column contract before anything is written.
3. **Build a candidate.** Bronze, silver and gold are written to `warehouse/apolion.candidate.sqlite`, and the 28 quality checks run against it.
4. **Decide.**
   - All critical checks pass: the candidate is **published** to `warehouse/apolion.sqlite` in one atomic replace.
   - A critical check fails: the candidate is **quarantined** in `warehouse/quarantine/`, and the published warehouse is **not changed**.
5. **Log.** Every run appends one line to `warehouse/pipeline_runs.jsonl`, whatever the outcome.

A failed run can never remove the last good data. That was a real defect in version 0.2.0, and it is now covered by tests.

## Exit codes

| Code | Meaning | Published warehouse |
|-----:|---------|---------------------|
| 0 | Success; the new build is published | Replaced |
| 1 | A critical data-quality check failed | Unchanged; the build is in `quarantine/` |
| 2 | A source extract is missing or violates the column contract | Unchanged; nothing was built |
| 3 | Another run holds the lock | Unchanged; nothing was touched |
| 4 | Unexpected internal error | Unchanged; the partial build is in `quarantine/` |

If a run was killed and the lock was left behind, delete `warehouse/pipeline.lock` after confirming that no run is active. Exit code 3 explains this.

## Outputs

- `warehouse/apolion.sqlite`: the published warehouse. Open it with any SQLite client.
- `warehouse/pipeline_runs.jsonl`: the run history, with status, batch id, stage counts, warnings, quarantine path and duration.
- `warehouse/quarantine/`: failed builds, kept for inspection. The `dq_results` table inside each one shows which check failed.

## Layout

```
src/apolion/
  config.py       paths, source contract, filenames, money bound
  parsing.py      exact, strict parsers (integers, cents, ISO dates)
  bronze.py       source reading, contract enforcement, bronze load
  rules.py        ordered first-failure rule engine and reject records
  silver.py       typed, validated entity builders and build_silver
  gold.py         runs the gold SQL scripts
  quality.py      data-quality checks and their severities
  publish.py      build lock, atomic publish, quarantine
  runlog.py       append-only run log
  pipeline.py     orchestration of one run
  generate.py     deterministic synthetic sources with an injected-defect manifest
sql/gold/         dimensional model as SQL, executed in lexical order
scripts/          command-line entry point
tests/unit/       parsers, rules, silver builders, contracts, DQ, publication, run log, generator
tests/integration/ pipeline guarantees, failure modes, CLI exit codes
.github/workflows/ CI: tests and the pipeline on Ubuntu and Windows, Python 3.11 and 3.13
docs/             architecture decisions and implementation status
```

## Example analytical query

Money is stored as integer cents. `revenue` is a convenience column for display.

```sql
SELECT country, category,
       SUM(revenue_cents) AS revenue_cents,
       ROUND(SUM(revenue_cents) / 100.0, 2) AS revenue,
       SUM(order_lines) AS order_lines
FROM gold_mart_daily_revenue
GROUP BY country, category
ORDER BY revenue_cents DESC;
```

## What the platform guarantees

- **Safe publication:** the published warehouse changes only when every critical check passes. Failed builds are quarantined, never published (ADR-014).
- **Single writer:** a lock prevents two runs from building at the same time (ADR-017).
- **Source contract:** every extract must contain the documented columns. Extra columns are kept. A violation fails before anything is written (ADR-009).
- **Exact identifiers and money:** identifiers are exact integers. Money is integer cents. A price with more than two decimals is rejected, never rounded. Reconciliation is exact equality, with no tolerance (ADR-011, ADR-015).
- **No silent loss:** every bronze row is either in silver or in `silver_rejects`, with its reason and raw payload. Row conservation is a critical check for every entity.
- **Quality gates:** 28 checks per batch. 25 are critical and 3 are warnings. All are stored in `dq_results`.
- **Reproducibility:** the same seed produces byte-identical sources, and reruns on the same input produce identical counts.
- **Observability:** every run is logged, including skipped, invalid and failed runs.
