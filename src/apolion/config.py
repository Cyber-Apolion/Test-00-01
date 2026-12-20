"""Project-wide paths and constants. All paths are resolved from the repository root,
so the code behaves the same on Windows 10 and Linux."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_GOLD_DIR = PROJECT_ROOT / "sql" / "gold"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_DB_PATH = PROJECT_ROOT / "warehouse" / "apolion.sqlite"

# Source entities ingested by the bronze layer. Order is significant: silver
# orders depend on the validated customers and products.
ENTITIES = ("customers", "products", "orders")

# Source data contract: every extract must contain at least these columns.
# Extra columns are allowed and preserved in bronze.
SOURCE_SCHEMA: dict[str, tuple[str, ...]] = {
    "customers": ("customer_id", "name", "email", "country", "signup_date"),
    "products": ("product_id", "product_name", "category", "list_price"),
    "orders": ("order_id", "customer_id", "product_id", "quantity", "unit_price", "order_date"),
}

# Source files are read with the BOM-tolerant codec, because extracts saved by
# Windows tools (Excel, PowerShell) often start with a UTF-8 byte-order mark.
SOURCE_ENCODING = "utf-8-sig"
