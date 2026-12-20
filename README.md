# APOLION P00-01 — Lightweight Medallion Data Platform

A local, reproducible data platform that ingests source extracts, applies a
bronze → silver → gold medallion design, enforces data-quality gates and
publishes a dimensional model ready for BI.

It runs on Windows 10 or Linux with Python 3.10+, `pandas` and `pytest`. It has
no paid services and no network dependency.

- Architecture and decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- What is implemented, what is pending, and what was verified: [docs/IMPLEMENTATION_STATUS.md](docs/IMPLEMENTATION_STATUS.md)
- Version history: [CHANGELOG.md](CHANGELOG.md)

## Quick start

From the repository root, in PowerShell (Windows) or a shell (Linux):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux: source .venv/bin/activate
pip install -r requirements.txt

python scripts/run_pipeline.py all      # generate synthetic sources if missing, then run
python -m pytest                        # full test suite
```

Other commands:

```bash
python scripts/run_pipeline.py generate --seed 7   # regenerate sources with another seed
python scripts/run_pipeline.py run -v              # rerun bronze -> silver -> gold -> DQ, with progress logs
```

### Exit codes

| Code | Meaning |
|-----:|---------|
| 0 | Success. |
| 1 | A critical data-quality check failed. Results are persisted in `dq_results`. |
| 2 | A source extract is missing or violates the column contract. The warehouse is left untouched. |

### Outputs

- `warehouse/apolion.sqlite` — the warehouse. Open it with any SQLite client.
- `warehouse/pipeline_runs.jsonl` — one JSON line per run (success, failure or error), with stage counts and duration. It is kept across full refreshes.

## Layout

```
src/apolion/        Python package
  config.py         paths, source schema contract, encoding
  generate.py       deterministic source generator with injected defects
  layers.py         source validation, bronze loader, silver rule engine
  quality.py        SQL data-quality checks and severity model
  pipeline.py       orchestration, run log, failure recording
sql/gold/           dimensional model as SQL, executed in lexical order
scripts/            command-line entry point
tests/unit/         casting, rule engine, source contract, generator, DQ logic
tests/integration/  end-to-end pipeline, failure modes, CLI exit codes
.github/workflows/  CI: tests and pipeline run on Ubuntu and Windows
docs/               architecture decisions and implementation status
```

## Example analytical query

```sql
SELECT country, category,
       ROUND(SUM(revenue), 2) AS revenue,
       SUM(order_lines)       AS order_lines
FROM gold_mart_daily_revenue
GROUP BY country, category
ORDER BY revenue DESC;
```

## What the pipeline guarantees

- **Source contract:** every extract must contain the documented columns. Extra columns are kept. A violation fails before the warehouse is touched.
- **Safe refresh:** sources are validated before the previous warehouse is replaced, so a bad extract never destroys the last good build.
- **Traceability:** bronze keeps every source row as text, with batch id, ingest time, source file and row number.
- **No silent loss:** every bronze row is either in silver or in `silver_rejects`, with its reason and raw payload. Row conservation is a critical check.
- **Exact identifiers:** IDs are parsed as exact integers. Values that are not plain integers in the int64 range are rejected, never rounded.
- **Quality gates:** 18 checks run per batch and are stored in `dq_results`. 15 are critical and 3 are warnings. A failed critical check exits with code 1 after the results are saved.
- **Reconciliation:** gold revenue equals silver line amounts to within one cent.
- **Reproducibility:** the same seed produces byte-identical sources, and reruns produce identical counts.
- **Observability:** every run is logged with status, stage counts, warnings and duration.
