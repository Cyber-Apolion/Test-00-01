"""Silver layer: typed, validated, de-duplicated records.

Each entity has one builder that returns a ``Partition``. Builders take the raw
bronze frame and return only typed, accepted rows plus the rejects, so they can be
tested without a database.

Money is integer cents (ADR-015). Identifiers are exact integers (ADR-011).
"""

from __future__ import annotations

import sqlite3

import pandas as pd

from apolion.config import ENTITIES, MAX_LINE_CENTS
from apolion.parsing import clean_text, parse_cents, parse_date, parse_int
from apolion.rules import Partition, partition


def _int_array(values: list[int | None]) -> pd.array:
    return pd.array(values, dtype="Int64")


def _text(values, transform=None) -> list[str | None]:
    out: list[str | None] = []
    for value in values:
        text = clean_text(value)
        out.append(None if text is None else (transform(text) if transform else text))
    return out


def build_customers(raw: pd.DataFrame) -> Partition:
    typed = pd.DataFrame(
        {
            "customer_id": _int_array([parse_int(v) for v in raw["customer_id"]]),
            "name": _text(raw["name"]),
            # Missing name, email or signup date are warning-level DQ issues, not rejects.
            "email": _text(raw["email"], str.lower),
            "country": _text(raw["country"], str.upper),
            "signup_date": [parse_date(v) for v in raw["signup_date"]],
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
            "product_id": _int_array([parse_int(v) for v in raw["product_id"]]),
            "product_name": _text(raw["product_name"]),
            "category": _text(raw["category"]),
            "list_price_cents": _int_array([parse_cents(v) for v in raw["list_price"]]),
        },
        index=raw.index,
    )
    key, price = typed["product_id"], typed["list_price_cents"]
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
    return Partition(part.accepted.astype({"product_id": "int64", "list_price_cents": "int64"}), part.rejects)


def _line_amounts(quantities: list[int | None], prices: list[int | None]) -> tuple[list[int | None], list[bool]]:
    """Exact line totals in cents, computed with Python integers.

    Returns the amount (None when it cannot be computed or is out of range) and a
    flag marking the rows whose amount exceeded ``MAX_LINE_CENTS``.
    """
    amounts: list[int | None] = []
    too_big: list[bool] = []
    for qty, price in zip(quantities, prices):
        if qty is None or price is None:
            amounts.append(None)
            too_big.append(False)
            continue
        amount = qty * price
        if abs(amount) > MAX_LINE_CENTS:
            amounts.append(None)
            too_big.append(True)
        else:
            amounts.append(amount)
            too_big.append(False)
    return amounts, too_big


def build_orders(raw: pd.DataFrame, valid_customer_ids: list[int], valid_product_ids: list[int]) -> Partition:
    quantities = [parse_int(v) for v in raw["quantity"]]
    prices = [parse_cents(v) for v in raw["unit_price"]]
    amounts, too_big = _line_amounts(quantities, prices)
    typed = pd.DataFrame(
        {
            "order_id": _int_array([parse_int(v) for v in raw["order_id"]]),
            "customer_id": _int_array([parse_int(v) for v in raw["customer_id"]]),
            "product_id": _int_array([parse_int(v) for v in raw["product_id"]]),
            "quantity": _int_array(quantities),
            "unit_price_cents": _int_array(prices),
            "order_date": [parse_date(v) for v in raw["order_date"]],
            "line_amount_cents": _int_array(amounts),
        },
        index=raw.index,
    )
    oid, cid, pid = typed["order_id"], typed["customer_id"], typed["product_id"]
    qty, price = typed["quantity"], typed["unit_price_cents"]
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
            ("invalid_order_date", typed["order_date"].isna()),
            ("amount_out_of_range", pd.Series(too_big, index=typed.index)),
            ("unknown_product_id", ~pid.isin(valid_product_ids)),
            ("unknown_customer_id", ~cid.isin(valid_customer_ids)),
        ],
        dedupe_on="order_id",
    )
    int_cols = {c: "int64" for c in ("order_id", "customer_id", "product_id", "quantity", "unit_price_cents", "line_amount_cents")}
    return Partition(part.accepted.astype(int_cols), part.rejects)


def build_silver(con: sqlite3.Connection) -> dict[str, int]:
    """Read bronze tables, write silver tables and ``silver_rejects``.

    Returns accepted and rejected row counts, keyed by table name.
    """
    raw = {e: pd.read_sql_query(f"SELECT * FROM bronze_{e}", con) for e in ENTITIES}

    customers = build_customers(raw["customers"])
    products = build_products(raw["products"])
    orders = build_orders(
        raw["orders"],
        valid_customer_ids=customers.accepted["customer_id"].tolist(),
        valid_product_ids=products.accepted["product_id"].tolist(),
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
