# Architecture

## Overview

```mermaid
flowchart LR
    S[(Source extracts<br/>customers / products / orders CSV)] -->|validate contract| V{{Contract check}}
    V -->|invalid| X1[exit 2, nothing written]
    V -->|valid| B[(Bronze<br/>candidate)]
    B -->|parse exactly, rules| SI[(Silver<br/>candidate)]
    B -->|rejects + reason + payload| R[(silver_rejects)]
    SI -->|SQL scripts 01..04| G[(Gold<br/>candidate)]
    B & SI & G --> Q{{28 quality checks}}
    Q -->|any critical failure| QU[(quarantine/<br/>failed build)]
    Q -->|all critical pass| P[(Published warehouse<br/>apolion.sqlite)]
    P --> BI[SQL clients / BI tools]
    L[(pipeline_runs.jsonl)] -.one line per run.- Q
```

| Layer / concern | Purpose | Module |
|-----------------|---------|--------|
| Contract        | Source column contract, file presence | `bronze.py`, `config.py` |
| Parsing         | Exact, strict value parsing           | `parsing.py` |
| Bronze          | Faithful text copy with lineage       | `bronze.py` |
| Rules           | Ordered first-failure validation      | `rules.py` |
| Silver          | Typed, validated, de-duplicated data  | `silver.py` |
| Gold            | Dimensional model in SQL              | `gold.py`, `sql/gold/` |
| Quality         | 28 SQL checks with severities         | `quality.py` |
| Publication     | Lock, atomic replace, quarantine      | `publish.py` |
| Run log         | Operational history                   | `runlog.py` |
| Orchestration   | One run, end to end                   | `pipeline.py` |

Each module has a single responsibility and can be tested without the others. The
silver builders take a raw pandas frame and return a `Partition`, so they run without a
database.

## Protocol of one run

1. **Acquire the lock** (`publish.build_lock`). If it is held, stop with exit code 3 and touch nothing.
2. **Validate the sources** (`bronze.read_sources`). A failure stops here, before any file in the warehouse directory is written.
3. **Build the candidate** at `warehouse/apolion.candidate.sqlite`: bronze, silver, gold, then the checks.
4. **Decide.**
   - Any critical failure: move the candidate to `quarantine/`, raise `DataQualityError`. The published file is not changed.
   - Otherwise: `os.replace` the candidate over the published file (atomic).
5. **Log** one record to `pipeline_runs.jsonl` in a `finally` block, whatever the outcome.

If the build raises an unexpected exception, the partial candidate is quarantined in the
same way, so it can be inspected, and the published file is still unchanged.

## Architecture decision records

### ADR-001 — SQLite as the local warehouse
- **Context:** Windows 10, 8 GB RAM, no package installs in the sandbox, no paid services.
- **Decision:** SQLite from the standard library. It needs no install, is one file, and handles 200,000 orders in about 6 seconds (measured, see the status report).
- **Consequence:** the gold SQL is ANSI-style, so it can move to DuckDB, Postgres, dbt or Spark SQL with little change.

### ADR-002 — Validation in Python, gold and quality in SQL
- **Decision:** silver validation is a small, tested rule engine in Python, because it needs reason codes and payload capture. Gold and every quality check are SQL, so analysts can review them and dbt can adopt them later.

### ADR-003 — Ordered rules, first failing reason wins
- **Decision:** each rule is evaluated in a fixed order, and a row takes the reason of the first rule it fails. Each defect therefore maps to exactly one reason, and reject counts are deterministic.

### ADR-004 — Full refresh per run
- **Context:** incremental loading needs watermarks, merge logic and late-data handling. The current sources do not need that, and the directive prioritises reproducibility.
- **Decision:** every run builds a complete candidate and publishes it if it passes. Reruns on the same input produce identical counts (tested).
- **Consequence:** incremental MERGE and watermarking are pending. The run log lives outside the warehouse (ADR-010), so history survives refreshes.

### ADR-005 — Rejects are retained, not dropped
- **Decision:** rejected rows go to `silver_rejects` with the table, source row number, reason and a JSON payload of the raw values.
- **Consequence:** `bronze = silver + rejects` is a critical check for every entity.

### ADR-006 — Severities and what they block
- **Decision:** a `critical` failure blocks publication. A `warning` is recorded and does not block. Every check result is stored in `dq_results` in the candidate, and so in the quarantined file when the build fails.
- **Why this changed in 0.3.0:** in 0.2.0 the published file was replaced before the checks ran, so a failed check still destroyed the last good data. ADR-014 fixes that.

### ADR-007 — Synthetic data with a manifest of injected defects
- **Decision:** the generator is seeded and returns the exact count of each defect it injects. Tests assert that the pipeline rejects precisely those rows.

### ADR-008 — No external network calls
- **Decision:** ingestion uses local files only. API ingestion (retries, pagination, rate limits) is pending and is not claimed as implemented.

### ADR-009 — Source data contract, validated before any write
- **Decision:** `config.SOURCE_SCHEMA` lists the required columns for each extract. `bronze.read_sources` validates every file before the run writes anything. A missing file raises `FileNotFoundError`; a missing column raises `SchemaError`. Both are reported as exit code 2 with a precise message. Extra columns are allowed and preserved.

### ADR-010 — Operational run log outside the warehouse
- **Decision:** each run appends one JSON line to `warehouse/pipeline_runs.jsonl`: the status (`success`, `dq_failed`, `invalid_source`, `skipped_locked` or `error`), batch id, `published`, quarantine path, stage counts, warnings, message and duration. It is written in a `finally` block, so every outcome is recorded.

### ADR-011 — Exact identifier parsing and strict dates
- **Context:** parsing identifiers through float silently corrupted integers above 2^53 (`9999999999999999999` became `1.0000000000000002e+19`). `pd.to_datetime` also accepted non-padded dates such as `2025-1-1`.
- **Decision:** identifiers match `-?\d+` and are converted exactly, and values outside int64 are rejected. Dates must match `YYYY-MM-DD` and must exist in the calendar (`2024-02-30` is rejected).

### ADR-012 — Encoding tolerance for Windows-produced extracts
- **Decision:** sources are read as `utf-8-sig`, so a byte-order mark added by Windows tools does not corrupt the first column name. CRLF line endings are handled by the CSV parser.

### ADR-013 — Failure classes and their logging
- **Decision:** the pipeline separates four failure classes and records each with its own status:
  - **Invalid source** (`FileNotFoundError`, `SchemaError`): a user-correctable data problem. Logged as a message, with no traceback. Exit 2.
  - **Quality failure** (`DataQualityError`): the data violates a critical rule. The build is quarantined. Exit 1.
  - **Lock held** (`BuildInProgress`): another run is active. Exit 3.
  - **Unexpected error**: anything else. Logged with its traceback, and the partial build is quarantined. Exit 4.
- **Why:** a missing gold directory is a *configuration* problem, not a data problem, so it is raised as `RuntimeError` and classified as an error, not as invalid source.

### ADR-014 — Atomic publication: build a candidate, promote only on success
- **Context:** the defect found in the audit: a failed critical check still replaced the published warehouse with the bad build. Reproduced: a warehouse with 296 order lines was reduced to 0 by a failed run.
- **Decision:** every run builds `apolion.candidate.sqlite`. Only when all critical checks pass is it moved over the published file, with `os.replace`, which is atomic on the same volume. A failed candidate moves to `quarantine/apolion.<batch>.sqlite`. The candidate's connection is closed before the replace, because Windows refuses to replace an open file.
- **Verified:** after a failed run, the published file is byte-identical to its previous contents (tested by comparing the bytes), and the quarantined file keeps the failing check's evidence.

### ADR-015 — Money is integer cents
- **Context:** summing floats accumulates drift. Measured on 200,000 random line amounts, a float sum and an exact cent sum diverged in the fractional part, so an exact equality check on floats would be unreliable.
- **Decision:** every amount is an integer number of cents: `unit_price_cents`, `line_amount_cents`, `revenue_cents`. A price with more than two decimals is rejected (`invalid_unit_price`), never rounded. Reconciliation is exact integer equality, with no tolerance. `revenue` is a display column, computed as cents / 100.
- **Bound:** a line amount above 10^15 cents is rejected as `amount_out_of_range`. This keeps the sum of every realistic dataset far below the int64 limit, and it is tested in Python, where integers never overflow.

### ADR-016 — One module per layer, no shared catch-all
- **Context:** version 0.2.0 kept bronze, silver and the rule engine in one file, `layers.py`, which made it hard to see what each layer owns.
- **Decision:** the code is split by responsibility: `bronze.py`, `silver.py`, `rules.py`, `gold.py`, `quality.py`, `publish.py`, `runlog.py`, `pipeline.py`, and `parsing.py` for the exact parsers. Each module imports only from modules below it, so the dependency graph has no cycles.

### ADR-017 — Single writer through a lock file
- **Context:** two runs writing the same candidate would corrupt each other.
- **Decision:** `publish.build_lock` creates `warehouse/pipeline.lock` with exclusive creation (`O_CREAT | O_EXCL`). A second run exits with code 3 and touches no file, including the other run's lock. The lock is removed in a `finally`.
- **Known limitation:** a process killed hard leaves the lock behind. The exit message says to delete it after confirming that no run is active. Automatic stale-lock detection is pending.

### ADR-018 — Unique batch identifiers
- **Context:** the batch id had one-second resolution, so two runs in the same second shared an id.
- **Decision:** `batch_<timestamp>_<8 hex chars of uuid4>`. Ids are unique, and they are still sortable by time.

### ADR-019 — Pinned dependencies and the supported Python range
- **Context:** the README claimed Python 3.10, but pandas 3.0 requires Python 3.11 or later. Dependencies were also unpinned.
- **Decision:** `pyproject.toml` declares `requires-python >=3.11` and `pandas>=3.0,<4`. `requirements.txt` pins the versions used for the validated runs (`pandas==3.0.5`, `pytest==9.1.1`). CI covers Python 3.11 and 3.13 on Ubuntu and Windows.

## Data model (gold)

- `gold_dim_customer`: `customer_sk` (surrogate, by natural-key order), `customer_id`, `customer_name`, `email`, `country`, `signup_date`.
- `gold_dim_product`: `product_sk`, `product_id`, `product_name`, `category`, `list_price_cents`.
- `gold_fct_orders`: grain is one accepted order line. Keys `customer_sk`, `product_sk`. Measures `quantity`, `unit_price_cents`, `line_amount_cents`.
- `gold_mart_daily_revenue`: grain is day × country × category. Measures `order_lines`, `units`, `revenue_cents` (authoritative), `revenue` (display).

**Known limitation:** surrogate keys come from `ROW_NUMBER()` and are stable only while the set of natural keys is stable. A production build would persist them across runs.
