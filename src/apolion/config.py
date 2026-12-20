"""Project-wide paths, constants and the source data contract.

All paths are resolved from the repository root so the code behaves the same on
Windows 10 and Linux.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_GOLD_DIR = PROJECT_ROOT / "sql" / "gold"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
WAREHOUSE_DIR = PROJECT_ROOT / "warehouse"
DEFAULT_DB_PATH = WAREHOUSE_DIR / "apolion.sqlite"

# Filenames inside the warehouse directory. A run builds into CANDIDATE_FILENAME
# and only replaces DEFAULT_DB_PATH once every critical check has passed (ADR-014).
CANDIDATE_FILENAME = "apolion.candidate.sqlite"
QUARANTINE_DIRNAME = "quarantine"
RUN_LOG_FILENAME = "pipeline_runs.jsonl"
LOCK_FILENAME = "pipeline.lock"

# Source entities. Order matters: silver orders depend on validated customers and products.
ENTITIES = ("customers", "products", "orders")

# Source data contract: each extract must contain at least these columns.
# Extra columns are allowed and preserved in bronze (ADR-009).
SOURCE_SCHEMA: dict[str, tuple[str, ...]] = {
    "customers": ("customer_id", "name", "email", "country", "signup_date"),
    "products": ("product_id", "product_name", "category", "list_price"),
    "orders": ("order_id", "customer_id", "product_id", "quantity", "unit_price", "order_date"),
}

# Source files are read with a BOM-tolerant codec (ADR-012).
SOURCE_ENCODING = "utf-8-sig"

# Money is stored as integer cents everywhere (ADR-015). A single order line above
# this bound (10^15 cents = 10 trillion units) is rejected as out of range, which keeps
# every sum far below the int64 limit.
MAX_LINE_CENTS = 10**15
