# Architecture

## Overview

```mermaid
flowchart LR
    S[(Source extracts<br/>customers / products / orders CSV)] -->|validate contract, load as text| B[(Bronze<br/>bronze_*)]
    B -->|type, validate, dedupe| SI[(Silver<br/>silver_*)]
    B -->|rejected rows + reason + payload| R[(silver_rejects)]
    SI -->|SQL scripts 01..04| G[(Gold<br/>dim_customer, dim_product,<br/>fct_orders, mart_daily_revenue)]
    B & SI & G --> Q{{Data quality<br/>18 checks}}
    Q --> D[(dq_results)]
    P[(pipeline_runs.jsonl<br/>one line per run)]
    G --> BI[SQL clients / BI tools]
```

| Layer   | Purpose                                 | Implementation                           |
|---------|-----------------------------------------|------------------------------------------|
| Bronze  | Faithful, auditable copy of the sources | pandas `read_csv(dtype=str)` → SQLite    |
| Silver  | Typed, validated, de-duplicated records | pandas rule engine (`layers.py`)         |
| Gold    | Star schema and aggregated mart         | SQL scripts run in order (`sql/gold/`)   |
| Quality | Critical and warning checks per batch   | SQL statements (`quality.py`)            |
| Run log | Operational history of every run        | JSON Lines outside the warehouse         |

## Execution order of a run

1. **Validate** every source extract against the contract (`read_sources`). A failure stops here, before the warehouse is touched.
2. **Replace** the previous warehouse (full refresh).
3. **Bronze** load of all three extracts with batch metadata.
4. **Silver** build, writing accepted rows and `silver_rejects`.
5. **Gold** SQL scripts, in lexical order.
6. **Quality** checks, persisted to `dq_results`.
7. **Decide:** a failed critical check raises `DataQualityError`.
8. **Log:** exactly one line is appended to `pipeline_runs.jsonl`, whatever the outcome.

## Architecture decision records

### ADR-001 — SQLite as the local warehouse, not DuckDB, Spark or a server database
- **Context:** Windows 10, 8 GB RAM, no package installs in the current sandbox, no paid services.
- **Decision:** SQLite from the Python standard library. It needs no install, is a single file, handles 200,000 orders in about 3 seconds (measured), and supports standard SQL with window functions.
- **Consequence:** the gold SQL is portable ANSI-style SQL, so it can move to DuckDB, Postgres, dbt or Spark SQL with little change. Scale limits are in the status report.

### ADR-002 — Silver validation in pandas, gold and quality in SQL
- **Context:** silver needs row-level logic with reason codes and payload capture, which is awkward in pure SQL. Gold is set-based and is what analysts query.
- **Decision:** silver uses a small, testable rule engine in Python. Gold and every quality check are SQL, so they can be reviewed by analysts and ported to dbt later.

### ADR-003 — Ordered rules, first failing reason wins
- **Decision:** each rule is evaluated in a fixed order and a row is labelled with the first rule it fails. Reject counts are deterministic and each defect maps to one reason.
- **Consequence:** reason codes are stable across runs, so they can be trended.

### ADR-004 — Full refresh per run
- **Context:** incremental loading needs watermarks, merge logic and late-data handling. The current sources do not need that, and the directive prioritises reproducibility.
- **Decision:** each run replaces the warehouse. Reruns on the same input produce identical counts (tested).
- **Consequence:** incremental MERGE and watermarking are pending. Run history lives outside the warehouse (ADR-010) so it survives refreshes.

### ADR-005 — Rejects are retained, not dropped
- **Decision:** rejected rows go to `silver_rejects` with table, source row number, reason and a JSON payload of the raw values. A row is never removed without a record.
- **Consequence:** `bronze = silver + rejects` is a critical check for every entity.

### ADR-006 — Severity model and persist-then-raise
- **Decision:** `critical` failures abort the run with `DataQualityError`. `warning` failures are recorded and do not block. Results are written to `dq_results` before the exception is raised, so a failed run still leaves evidence.

### ADR-007 — Synthetic data with a manifest of injected defects
- **Decision:** the generator is seeded and returns the exact count of each defect it injects. Tests assert the pipeline rejects precisely those rows, which tests the rules rather than only the happy path.

### ADR-008 — No external network calls in this iteration
- **Decision:** ingestion uses local files only. API ingestion (retries, pagination, rate limits) is pending and is not claimed as implemented.

### ADR-009 — Source data contract, validated before the warehouse is touched
- **Context:** a renamed or dropped column in a source system surfaced as an obscure `KeyError` deep in the pipeline, and it destroyed the previous warehouse first.
- **Decision:** `config.SOURCE_SCHEMA` lists the required columns for each extract. `read_sources` validates every file before any write. A missing file raises `FileNotFoundError` and a missing column raises `SchemaError`, and both name the problem. Extra columns are allowed and preserved in bronze.
- **Consequence:** the CLI returns exit code 2 with a clear message, and the last good warehouse stays intact (tested).

### ADR-010 — Operational run log outside the warehouse
- **Context:** full refresh deletes the database, which would also delete `dq_results` history.
- **Decision:** each run appends one JSON line to `pipeline_runs.jsonl` beside the database. It records status (`success`, `dq_failed` or `error`), batch id, stage counts, warnings, the failure message and duration. The record is written in a `finally` block, so a failure is logged too (tested).

### ADR-011 — Exact identifier parsing, strict dates, and finite decimals
- **Context:** parsing IDs through float silently corrupts integers above 2^53 (`9999999999999999999` became `1.0000000000000002e+19`). `pd.to_datetime` also accepted non-padded dates such as `2025-1-1`.
- **Decision:** identifiers are matched with `-?\d+` and converted exactly to a nullable Int64, and values outside the int64 range become missing. Dates must match `YYYY-MM-DD`. Decimals must be finite, so `inf` is not a valid price.
- **Consequence:** a value that cannot be represented exactly is rejected with a reason, never rounded. Non-positive identifiers are rejected with `non_positive_*_id`.

### ADR-012 — Encoding tolerance for Windows-produced extracts
- **Decision:** sources are read as `utf-8-sig`, so a byte-order mark added by Windows tools does not corrupt the first column name. CRLF line endings are handled by the CSV parser.

### ADR-013 — Expected failures are messages, unexpected failures are tracebacks
- **Decision:** a missing or invalid source is logged as an error message without a traceback, because the user can fix it. Any other exception keeps its traceback in the logs and is recorded as `status = error`.

## Data model (gold)

- `gold_dim_customer` — `customer_sk` (surrogate, ordered by natural key), `customer_id`, `customer_name`, `email`, `country`, `signup_date`.
- `gold_dim_product` — `product_sk`, `product_id`, `product_name`, `category`, `list_price`.
- `gold_fct_orders` — grain: one accepted order line. Keys `customer_sk`, `product_sk`; measures `quantity`, `unit_price`, `line_amount`.
- `gold_mart_daily_revenue` — grain: day × country × category. Measures `order_lines`, `units`, `revenue`.

**Known limitation:** surrogate keys come from `ROW_NUMBER()` and are stable only while the set of natural keys is stable. A production build would persist keys across runs.
