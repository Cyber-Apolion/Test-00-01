"""Deterministic synthetic source generator.

Produces three CSV "source system" extracts (customers, products, orders) and
injects a known set of data-quality defects. The returned manifest records
exactly how many defects of each kind were injected, so tests can verify that
the pipeline rejects precisely those rows and nothing else.
"""

from __future__ import annotations

import csv
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

COUNTRIES = ("BR", "US", "PT", "DE", "AR")
CATEGORIES = ("Software", "Hardware", "Services", "Training")
ORDER_DEFECTS = (
    "non_positive_quantity",
    "null_customer_id",
    "unknown_product_id",
    "invalid_order_date",
    "duplicate_order_id",
)
START_DATE = date(2025, 1, 1)

CUSTOMER_FIELDS = ["customer_id", "name", "email", "country", "signup_date"]
PRODUCT_FIELDS = ["product_id", "product_name", "category", "list_price"]
ORDER_FIELDS = ["order_id", "customer_id", "product_id", "quantity", "unit_price", "order_date"]


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def generate_sources(
    out_dir: str | Path,
    *,
    n_customers: int = 200,
    n_products: int = 40,
    n_orders: int = 5000,
    seed: int = 42,
    defect_rate: float = 0.02,
) -> dict:
    """Write customers.csv, products.csv and orders.csv into ``out_dir``.

    Returns a manifest: ``{"row_counts": {...}, "injected": {entity: Counter}}``.
    ``injected`` counts *rejectable* defects (expected to be rejected by silver)
    plus ``missing_email_warning`` (expected to raise a non-blocking DQ warning).
    """
    if not 0.0 <= defect_rate < 1.0:
        raise ValueError("defect_rate must be in [0, 1)")

    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    injected: dict[str, Counter] = {"customers": Counter(), "products": Counter(), "orders": Counter()}

    # --- customers -----------------------------------------------------------
    customer_rows: list[dict] = []
    for cid in range(1, n_customers + 1):
        email = f"customer{cid}@example.com"
        if rng.random() < defect_rate:
            email = ""  # warning-only defect: kept, but flagged by DQ
            injected["customers"]["missing_email_warning"] += 1
        row = {
            "customer_id": str(cid),
            "name": f"Customer {cid:04d}",
            "email": email,
            "country": rng.choice(COUNTRIES),
            "signup_date": (START_DATE - timedelta(days=rng.randint(0, 900))).isoformat(),
        }
        customer_rows.append(row)
        if rng.random() < defect_rate:
            customer_rows.append(dict(row))  # exact duplicate of the source record
            injected["customers"]["duplicate_customer_id"] += 1

    # --- products ------------------------------------------------------------
    product_rows: list[dict] = []
    prices: dict[int, float] = {}
    for pid in range(1, n_products + 1):
        price = round(rng.uniform(5.0, 500.0), 2)
        prices[pid] = price
        row = {
            "product_id": str(pid),
            "product_name": f"Product {pid:03d}",
            "category": rng.choice(CATEGORIES),
            "list_price": f"{price:.2f}",
        }
        product_rows.append(row)
        if rng.random() < defect_rate:
            product_rows.append(dict(row))
            injected["products"]["duplicate_product_id"] += 1

    # --- orders --------------------------------------------------------------
    order_rows: list[dict] = []
    for oid in range(1, n_orders + 1):
        pid = rng.randint(1, n_products)
        row = {
            "order_id": str(oid),
            "customer_id": str(rng.randint(1, n_customers)),
            "product_id": str(pid),
            "quantity": str(rng.randint(1, 10)),
            "unit_price": f"{prices[pid]:.2f}",
            "order_date": (START_DATE + timedelta(days=rng.randint(0, 364))).isoformat(),
        }
        if rng.random() >= defect_rate:
            order_rows.append(row)
            continue

        kind = rng.choice(ORDER_DEFECTS)
        injected["orders"][kind] += 1
        if kind == "duplicate_order_id":
            order_rows.append(row)
            order_rows.append(dict(row))  # second copy is the defect
        elif kind == "non_positive_quantity":
            row["quantity"] = str(rng.choice([0, -1, -3]))
            order_rows.append(row)
        elif kind == "null_customer_id":
            row["customer_id"] = ""
            order_rows.append(row)
        elif kind == "unknown_product_id":
            row["product_id"] = str(n_products + 1000 + oid)  # never exists in products
            order_rows.append(row)
        elif kind == "invalid_order_date":
            row["order_date"] = "2025-13-45"
            order_rows.append(row)

    _write_csv(out / "customers.csv", CUSTOMER_FIELDS, customer_rows)
    _write_csv(out / "products.csv", PRODUCT_FIELDS, product_rows)
    _write_csv(out / "orders.csv", ORDER_FIELDS, order_rows)

    return {
        "row_counts": {
            "customers": len(customer_rows),
            "products": len(product_rows),
            "orders": len(order_rows),
        },
        "injected": {entity: dict(counts) for entity, counts in injected.items()},
    }
