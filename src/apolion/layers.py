"""Bronze and silver layers.

Bronze: raw CSV extracts loaded as text, plus ingestion metadata. Nothing is
altered, so the layer is a faithful audit copy of the source.

Silver: typed, validated and de-duplicated records. Every rejected row is
written to ``silver_rejects`` with its reason and the raw payload, so no row
is ever silently dropped.

Validation rules are evaluated in a fixed order and each row receives the
reason of the *first* rule it fails. This makes reject counts deterministic.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from apolion.config import ENTITIES, SOURCE_ENCODING, SOURCE_SCHEMA

META_PREFIX = "_"
REJECT_COLUMNS = ["table_name", "source_row_num", "reject_reason", "raw_payload"]
INT64_MIN, INT64_MAX = -(2**63), 2**63 - 1
_INT_RE = re.compile(r"-?\d+")
_DATE_RE = r"\d{4}-\d{2}-\d{2}"


class SchemaError(ValueError):
    """A source extract does not satisfy the data contract in config.SOURCE_SCHEMA."""


# --------------------------------------------------------------------------- #
# Bronze
# --------------------------------------------------------------------------- #
def read_source(source_dir: str | Path, entity: str) -> pd.DataFrame:
    """Read one extract as text and enforce its column contract."""
    path = Path(source_dir) / f"{entity}.csv"
    if not path.exists():
        raise FileNotFoundError(f"missing source extract: {path}")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False, encoding=SOURCE_ENCODING)
    missing = [c for c in SOURCE_SCHEMA[entity] if c not in raw.columns]
    if missing:
        raise SchemaError(f"{path.name} is missing required column(s): {', '.join(missing)}")
    return raw


def read_sources(source_dir: str | Path) -> dict[str, pd.DataFrame]:
    """Read and validate every source extract. Call this before touching the warehouse."""
    return {entity: read_source(source_dir, entity) for entity in ENTITIES}


def load_bronze(frames: dict[str, pd.DataFrame], con: sqlite3.Connection, batch_id: str, ingested_at: str) -> dict[str, int]:
    """Write validated extracts into ``bronze_<entity>`` as text. Returns row counts."""
    counts: dict[str, int] = {}
    for entity in ENTITIES:
        raw = frames[entity]
        raw = raw.copy()
        raw["_batch_id"] = batch_id
        raw["_ingested_at"] = ingested_at
        raw["_source_file"] = f"{entity}.csv"
        raw["_row_num"] = list(range(1, len(raw) + 1))
        raw.to_sql(f"bronze_{entity}", con, if_exists="replace", index=False)
        counts[entity] = len(raw)
    return counts


# --------------------------------------------------------------------------- #
# Type-casting helpers (pure functions, unit-tested)
# --------------------------------------------------------------------------- #
def _parse_int(value) -> int | None:
    """Exact integer parsing. Avoids float conversion, which corrupts large IDs."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _INT_RE.fullmatch(text):
        return None
    number = int(text)
    return number if INT64_MIN <= number <= INT64_MAX else None


def clean_text(s: pd.Series) -> pd.Series:
    """Strip whitespace; blank strings become missing values."""
    return s.str.strip().mask(lambda x: x == "")


def to_int(s: pd.Series) -> pd.Series:
    """Parse integers exactly into a nullable Int64 column.

    Anything that is not a plain integer within the int64 range becomes missing.
    """
    return pd.Series(pd.array([_parse_int(v) for v in s], dtype="Int64"), index=s.index)


def to_float(s: pd.Series) -> pd.Series:
    """Parse finite decimals. NaN, inf and garbage become missing."""
    num = pd.to_numeric(s.str.strip(), errors="coerce")
    return num.where(np.isfinite(num))


def to_date(s: pd.Series) -> pd.Series:
    """Parse strict ISO dates (YYYY-MM-DD). Anything else becomes NaT."""
    text = s.str.strip()
    strict = text.where(text.str.fullmatch(_DATE_RE))
    return pd.to_datetime(strict, format="%Y-%m-%d", errors="coerce")


# --------------------------------------------------------------------------- #
# Rule engine
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Partition:
    accepted: pd.DataFrame  # typed rows that passed every rule
    rejects: pd.DataFrame  # REJECT_COLUMNS, one row per rejected source row


def partition(
    table: str,
    raw: pd.DataFrame,
    typed: pd.DataFrame,
    rules: list[tuple[str, pd.Series]],
    dedupe_on: str | None = None,
) -> Partition:
    """Split ``typed`` rows into accepted and rejected.

    ``rules`` is an ordered list of ``(reason, failing_mask)``; a row gets the
    reason of the first mask that is True for it. If ``dedupe_on`` is given,
    later occurrences of a key already accepted are rejected as
    ``duplicate_<key>`` (the first occurrence wins).
    """
    reasons = pd.Series([None] * len(typed), index=typed.index, dtype="object")
    for reason, failing in rules:
        # fillna guards nullable (Int64) comparisons that yield <NA>.
        failing = failing.fillna(False).astype(bool)
        reasons[failing & reasons.isna()] = reason

    if dedupe_on is not None:
        open_keys = typed.loc[reasons.isna(), [dedupe_on]]
        dup = open_keys.duplicated(keep="first")
        reasons.loc[dup.index[dup.to_numpy()]] = f"duplicate_{dedupe_on}"

    accepted = typed.loc[reasons.isna()]
    rej_idx = reasons.index[reasons.notna()]
    data_cols = [c for c in raw.columns if not c.startswith(META_PREFIX)]
    payloads = [json.dumps(r, sort_keys=True) for r in raw.loc[rej_idx, data_cols].to_dict("records")]
    rejects = pd.DataFrame(
        {
            "table_name": [table] * len(rej_idx),
            "source_row_num": raw.loc[rej_idx, "_row_num"].to_numpy(),
            "reject_reason": reasons.loc[rej_idx].to_numpy(),
            "raw_payload": payloads,
        },
        columns=REJECT_COLUMNS,
    )
    return Partition(accepted=accepted, rejects=rejects)


# --------------------------------------------------------------------------- #
# Silver builders
# --------------------------------------------------------------------------- #
def build_customers(raw: pd.DataFrame) -> Partition:
    typed = pd.DataFrame(
        {
            "customer_id": to_int(raw["customer_id"]),
            "name": clean_text(raw["name"]),
            # Missing email / name / signup date are warning-level DQ issues, not rejects.
            "email": clean_text(raw["email"]).str.lower(),
            "country": clean_text(raw["country"]).str.upper(),
            "signup_date": to_date(raw["signup_date"]).dt.strftime("%Y-%m-%d"),
        },
        index=raw.index,
    )
    key = typed["customer_id"]
    part = partition(
        "customers",
        raw,
        typed,
        rules=[
            ("null_customer_id", key.isna()),
            ("non_positive_customer_id", key <= 0),
        ],
        dedupe_on="customer_id",
    )
    return Partition(part.accepted.astype({"customer_id": "int64"}), part.rejects)


def build_products(raw: pd.DataFrame) -> Partition:
    typed = pd.DataFrame(
        {
            "product_id": to_int(raw["product_id"]),
            "product_name": clean_text(raw["product_name"]),
            "category": clean_text(raw["category"]),
            "list_price": to_float(raw["list_price"]),
        },
        index=raw.index,
    )
    key, price = typed["product_id"], typed["list_price"]
    part = partition(
        "products",
        raw,
        typed,
        rules=[
            ("null_product_id", key.isna()),
            ("non_positive_product_id", key <= 0),
            ("invalid_list_price", price.isna() | (price <= 0)),
        ],
        dedupe_on="product_id",
    )
    return Partition(part.accepted.astype({"product_id": "int64"}), part.rejects)


def build_orders(raw: pd.DataFrame, valid_customer_ids: pd.Series, valid_product_ids: pd.Series) -> Partition:
    parsed_date = to_date(raw["order_date"])
    typed = pd.DataFrame(
        {
            "order_id": to_int(raw["order_id"]),
            "customer_id": to_int(raw["customer_id"]),
            "product_id": to_int(raw["product_id"]),
            "quantity": to_int(raw["quantity"]),
            "unit_price": to_float(raw["unit_price"]),
            "order_date": parsed_date.dt.strftime("%Y-%m-%d"),
        },
        index=raw.index,
    )
    oid, cid, pid = typed["order_id"], typed["customer_id"], typed["product_id"]
    qty, price = typed["quantity"], typed["unit_price"]
    part = partition(
        "orders",
        raw,
        typed,
        rules=[
            ("null_order_id", oid.isna()),
            ("non_positive_order_id", oid <= 0),
            ("null_customer_id", cid.isna()),
            ("non_positive_quantity", qty.isna() | (qty <= 0)),
            ("invalid_unit_price", price.isna() | (price <= 0)),
            ("invalid_order_date", parsed_date.isna()),
            ("unknown_product_id", ~pid.isin(valid_product_ids.tolist())),
            ("unknown_customer_id", ~cid.isin(valid_customer_ids.tolist())),
        ],
        dedupe_on="order_id",
    )
    acc = part.accepted.astype(
        {"order_id": "int64", "customer_id": "int64", "product_id": "int64", "quantity": "int64"}
    )
    acc = acc.assign(line_amount=acc["quantity"] * acc["unit_price"])
    return Partition(acc, part.rejects)


def build_silver(con: sqlite3.Connection) -> dict[str, int]:
    """Read bronze tables, write silver tables and ``silver_rejects``.

    Returns accepted and rejected row counts per entity.
    """
    raw = {e: pd.read_sql_query(f"SELECT * FROM bronze_{e}", con) for e in ENTITIES}

    customers = build_customers(raw["customers"])
    products = build_products(raw["products"])
    orders = build_orders(
        raw["orders"],
        valid_customer_ids=customers.accepted["customer_id"],
        valid_product_ids=products.accepted["product_id"],
    )

    tables = {"customers": customers, "products": products, "orders": orders}
    for entity, part in tables.items():
        part.accepted.to_sql(f"silver_{entity}", con, if_exists="replace", index=False)

    rejects = pd.concat([p.rejects for p in tables.values()], ignore_index=True)
    rejects.to_sql("silver_rejects", con, if_exists="replace", index=False)

    counts: dict[str, int] = {}
    for entity, part in tables.items():
        counts[f"silver_{entity}"] = len(part.accepted)
        counts[f"rejected_{entity}"] = len(part.rejects)
    return counts
