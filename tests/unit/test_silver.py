"""Silver builders on raw text frames: typing, rules, reasons and exact money."""

import json

import pandas as pd

from apolion.config import MAX_LINE_CENTS
from apolion.silver import build_customers, build_orders, build_products


def _raw(**cols) -> pd.DataFrame:
    df = pd.DataFrame({k: [str(x) for x in v] for k, v in cols.items()}, dtype=str)
    df["_row_num"] = range(1, len(df) + 1)
    df["_batch_id"] = "test"
    return df


# --- customers ------------------------------------------------------------------
def test_customers_normalise_and_reject_null_and_duplicate_keys():
    raw = _raw(
        customer_id=["1", "", "2", "2"],
        name=["A", "B", "C", "C"],
        email=["A@X.COM", "b@x.com", "", ""],
        country=["br", "us", "pt", "pt"],
        signup_date=["2024-01-01"] * 4,
    )
    part = build_customers(raw)
    assert part.accepted["customer_id"].tolist() == [1, 2]
    assert part.accepted["email"].iloc[0] == "a@x.com"
    assert part.accepted["country"].iloc[0] == "BR"
    assert part.accepted["email"].isna().iloc[1]  # kept: warning-level only
    assert sorted(part.rejects["reject_reason"]) == ["duplicate_customer_id", "null_customer_id"]


def test_customers_reject_non_positive_ids():
    raw = _raw(customer_id=["-5", "0", "7"], name=["a", "b", "c"], email=["x@x.x"] * 3,
               country=["br"] * 3, signup_date=["2024-01-01"] * 3)
    part = build_customers(raw)
    assert part.accepted["customer_id"].tolist() == [7]
    assert part.rejects["reject_reason"].tolist() == ["non_positive_customer_id", "non_positive_customer_id"]


def test_missing_optional_customer_fields_are_kept_as_nulls():
    raw = _raw(customer_id=["1"], name=["   "], email=[""], country=["BR"], signup_date=["not-a-date"])
    part = build_customers(raw)
    assert len(part.accepted) == 1 and part.rejects.empty
    row = part.accepted.iloc[0]
    assert pd.isna(row["name"]) and pd.isna(row["email"]) and pd.isna(row["signup_date"])


# --- products --------------------------------------------------------------------
def test_products_store_exact_cents_and_reject_bad_prices():
    raw = _raw(product_id=["1", "2", "3", "4", "5"], product_name=["p"] * 5, category=["Software"] * 5,
               list_price=["10.00", "0", "-5", "inf", "9.999"])
    part = build_products(raw)
    assert part.accepted["product_id"].tolist() == [1]
    assert part.accepted["list_price_cents"].tolist() == [1000]
    assert part.rejects["reject_reason"].tolist() == ["invalid_list_price"] * 4


# --- orders ----------------------------------------------------------------------
def _orders(**overrides) -> pd.DataFrame:
    base = dict(
        order_id=["1"], customer_id=["1"], product_id=["10"], quantity=["2"],
        unit_price=["5.50"], order_date=["2025-01-01"],
    )
    base.update(overrides)
    return _raw(**base)


def test_order_amounts_are_exact_integer_cents():
    raw = _orders(quantity=["3"], unit_price=["0.10"])
    part = build_orders(raw, [1], [10])
    assert part.accepted["line_amount_cents"].tolist() == [30]
    assert part.accepted["unit_price_cents"].tolist() == [10]


def test_each_order_rule_fires_with_its_own_reason():
    # Row numbers (1-based) and the defect each carries:
    #  1 valid                  2 null customer          3 quantity 0
    #  4 bad date               5 valid                  6 unknown product
    #  7 valid                  8 unknown customer       9 duplicate of order 7
    raw = _raw(
        order_id=["1", "2", "3", "4", "5", "6", "7", "8", "7"],
        customer_id=["1", "", "1", "1", "1", "1", "1", "99", "1"],
        product_id=["10", "10", "10", "10", "10", "11", "10", "10", "10"],
        quantity=["2", "2", "0", "2", "2", "2", "2", "2", "2"],
        unit_price=["5.50"] * 9,
        order_date=["2025-01-01", "2025-01-01", "2025-01-01", "bad", "2025-01-01",
                    "2025-01-01", "2025-01-01", "2025-01-01", "2025-01-01"],
    )
    part = build_orders(raw, [1], [10])
    assert part.accepted["order_id"].tolist() == [1, 5, 7]
    assert part.accepted["line_amount_cents"].tolist() == [1100, 1100, 1100]
    reasons = dict(zip(part.rejects["source_row_num"], part.rejects["reject_reason"]))
    assert reasons == {
        2: "null_customer_id",
        3: "non_positive_quantity",
        4: "invalid_order_date",
        6: "unknown_product_id",
        8: "unknown_customer_id",
        9: "duplicate_order_id",
    }


def test_price_with_more_than_two_decimals_is_rejected_not_rounded():
    raw = _orders(unit_price=["5.555"])
    part = build_orders(raw, [1], [10])
    assert part.accepted.empty
    assert part.rejects["reject_reason"].tolist() == ["invalid_unit_price"]


def test_amount_above_the_bound_is_rejected_without_overflow():
    # quantity * price exceeds MAX_LINE_CENTS: must be rejected, not wrapped around int64.
    raw = _orders(quantity=["9000000000"], unit_price=["9999999.99"])
    part = build_orders(raw, [1], [10])
    assert part.accepted.empty
    assert part.rejects["reject_reason"].tolist() == ["amount_out_of_range"]
    assert 9000000000 * 999999999 > MAX_LINE_CENTS


def test_rejects_keep_the_raw_payload_as_json():
    raw = _orders(quantity=["0"])
    part = build_orders(raw, [1], [10])
    payload = json.loads(part.rejects["raw_payload"].iloc[0])
    assert payload["quantity"] == "0" and payload["order_id"] == "1"
    assert "_row_num" not in payload and "_batch_id" not in payload
