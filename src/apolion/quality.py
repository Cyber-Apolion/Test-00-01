"""Data-quality checks.

Each check is a SQL statement returning the number of violations. Zero passes.
Severities:

* ``critical`` — a failure stops the batch from being published (ADR-006, ADR-014).
* ``warning``  — recorded for visibility; never blocks publication.

Money checks use exact integer equality on cents (ADR-015), not a tolerance.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from apolion.config import MAX_LINE_CENTS

SEVERITIES = ("critical", "warning")


class DataQualityError(RuntimeError):
    """Raised when at least one critical check fails."""


@dataclass(frozen=True)
class DQCheck:
    name: str
    table: str
    severity: str
    violation_sql: str  # single-row, single-column query returning an integer

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}, got {self.severity!r}")


@dataclass(frozen=True)
class CheckOutcome:
    batch_id: str
    check_name: str
    table_name: str
    severity: str
    violations: int
    passed: bool
    run_at: str


def run_checks(con: sqlite3.Connection, checks: list[DQCheck], batch_id: str, run_at: datetime) -> list[CheckOutcome]:
    outcomes: list[CheckOutcome] = []
    for check in checks:
        violations = int(con.execute(check.violation_sql).fetchone()[0] or 0)
        outcomes.append(
            CheckOutcome(
                batch_id=batch_id,
                check_name=check.name,
                table_name=check.table,
                severity=check.severity,
                violations=violations,
                passed=violations == 0,
                run_at=run_at.isoformat(),
            )
        )
    return outcomes


def persist_outcomes(con: sqlite3.Connection, outcomes: list[CheckOutcome]) -> None:
    if not outcomes:
        return
    df = pd.DataFrame([o.__dict__ for o in outcomes])
    df["passed"] = df["passed"].astype(int)
    df.to_sql("dq_results", con, if_exists="append", index=False)


def failed_critical(outcomes: list[CheckOutcome]) -> list[CheckOutcome]:
    return [o for o in outcomes if o.severity == "critical" and not o.passed]


def default_checks() -> list[DQCheck]:
    checks: list[DQCheck] = []

    # Bronze and silver: non-empty input, keys, and row conservation for each entity.
    for entity, key in (("customers", "customer_id"), ("products", "product_id"), ("orders", "order_id")):
        checks += [
            DQCheck(
                f"bronze_{entity}_not_empty",
                f"bronze_{entity}",
                "critical",
                f"SELECT CASE WHEN COUNT(*) = 0 THEN 1 ELSE 0 END FROM bronze_{entity}",
            ),
            DQCheck(
                f"silver_{entity}_pk_unique",
                f"silver_{entity}",
                "critical",
                f"SELECT COUNT(*) - COUNT(DISTINCT {key}) FROM silver_{entity}",
            ),
            DQCheck(
                f"silver_{entity}_reconciles_bronze",
                f"silver_{entity}",
                "critical",
                f"SELECT ABS((SELECT COUNT(*) FROM bronze_{entity}) "
                f"- (SELECT COUNT(*) FROM silver_{entity}) "
                f"- (SELECT COUNT(*) FROM silver_rejects WHERE table_name = '{entity}'))",
            ),
        ]

    checks += [
        DQCheck(
            "silver_products_positive_price",
            "silver_products",
            "critical",
            "SELECT COUNT(*) FROM silver_products WHERE list_price_cents <= 0",
        ),
        DQCheck(
            "silver_orders_no_null_keys",
            "silver_orders",
            "critical",
            "SELECT COUNT(*) FROM silver_orders WHERE order_id IS NULL OR customer_id IS NULL "
            "OR product_id IS NULL OR order_date IS NULL OR line_amount_cents IS NULL",
        ),
        DQCheck(
            "silver_orders_positive_amount",
            "silver_orders",
            "critical",
            "SELECT COUNT(*) FROM silver_orders WHERE line_amount_cents <= 0",
        ),
        DQCheck(
            "silver_orders_amount_matches_quantity_times_price",
            "silver_orders",
            "critical",
            "SELECT COUNT(*) FROM silver_orders WHERE line_amount_cents <> quantity * unit_price_cents",
        ),
        DQCheck(
            "silver_orders_amount_within_bound",
            "silver_orders",
            "critical",
            f"SELECT COUNT(*) FROM silver_orders WHERE ABS(line_amount_cents) > {MAX_LINE_CENTS}",
        ),
        DQCheck(
            "silver_orders_customer_fk",
            "silver_orders",
            "critical",
            "SELECT COUNT(*) FROM silver_orders o LEFT JOIN silver_customers c "
            "ON c.customer_id = o.customer_id WHERE c.customer_id IS NULL",
        ),
        DQCheck(
            "silver_orders_product_fk",
            "silver_orders",
            "critical",
            "SELECT COUNT(*) FROM silver_orders o LEFT JOIN silver_products p "
            "ON p.product_id = o.product_id WHERE p.product_id IS NULL",
        ),
        # Warnings: incomplete but usable records.
        DQCheck("silver_customers_email_present", "silver_customers", "warning",
                "SELECT COUNT(*) FROM silver_customers WHERE email IS NULL"),
        DQCheck("silver_customers_name_present", "silver_customers", "warning",
                "SELECT COUNT(*) FROM silver_customers WHERE name IS NULL"),
        DQCheck("silver_customers_signup_date_valid", "silver_customers", "warning",
                "SELECT COUNT(*) FROM silver_customers WHERE signup_date IS NULL"),
    ]

    # Gold: dimensional integrity, grain, and exact reconciliation back to silver.
    checks += [
        DQCheck(
            "gold_dim_customer_reconciles_silver",
            "gold_dim_customer",
            "critical",
            "SELECT ABS((SELECT COUNT(*) FROM gold_dim_customer) - (SELECT COUNT(*) FROM silver_customers))",
        ),
        DQCheck(
            "gold_dim_product_reconciles_silver",
            "gold_dim_product",
            "critical",
            "SELECT ABS((SELECT COUNT(*) FROM gold_dim_product) - (SELECT COUNT(*) FROM silver_products))",
        ),
        DQCheck(
            "gold_dim_customer_sk_unique",
            "gold_dim_customer",
            "critical",
            "SELECT COUNT(*) - COUNT(DISTINCT customer_sk) FROM gold_dim_customer",
        ),
        DQCheck(
            "gold_fct_orders_grain_unique",
            "gold_fct_orders",
            "critical",
            "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM gold_fct_orders",
        ),
        DQCheck(
            "gold_fct_orders_reconciles_silver",
            "gold_fct_orders",
            "critical",
            "SELECT ABS((SELECT COUNT(*) FROM gold_fct_orders) - (SELECT COUNT(*) FROM silver_orders))",
        ),
        DQCheck(
            "gold_fct_orders_no_orphan_keys",
            "gold_fct_orders",
            "critical",
            "SELECT COUNT(*) FROM gold_fct_orders WHERE customer_sk IS NULL OR product_sk IS NULL",
        ),
        DQCheck(
            "gold_fct_amount_reconciles_silver_exactly",
            "gold_fct_orders",
            "critical",
            "SELECT CASE WHEN (SELECT COALESCE(SUM(line_amount_cents), 0) FROM gold_fct_orders) "
            "<> (SELECT COALESCE(SUM(line_amount_cents), 0) FROM silver_orders) THEN 1 ELSE 0 END",
        ),
        DQCheck(
            "gold_mart_revenue_reconciles_silver_exactly",
            "gold_mart_daily_revenue",
            "critical",
            "SELECT CASE WHEN (SELECT COALESCE(SUM(revenue_cents), 0) FROM gold_mart_daily_revenue) "
            "<> (SELECT COALESCE(SUM(line_amount_cents), 0) FROM silver_orders) THEN 1 ELSE 0 END",
        ),
        DQCheck(
            "gold_mart_no_negative_revenue",
            "gold_mart_daily_revenue",
            "critical",
            "SELECT COUNT(*) FROM gold_mart_daily_revenue WHERE revenue_cents < 0",
        ),
    ]
    return checks
