import json

import pandas as pd

from apolion.layers import (
    REJECT_COLUMNS,
    build_customers,
    build_orders,
    build_products,
    clean_text,
    partition,
    to_date,
    to_float,
    to_int,
)


def _raw(**cols) -> pd.DataFrame:
    df = pd.DataFrame({k: [str(x) for x in v] for k, v in cols.items()})
    df["_row_num"] = range(1, len(df) + 1)
    df["_batch_id"] = "test"
    return df


# --- casting helpers -------------------------------------------------------
def test_clean_text_strips_and_nulls_blanks():
    s = pd.Series(["  Ana ", "", "   "], dtype="str")
    assert clean_text(s).tolist()[0] == "Ana"
    assert clean_text(s).isna().tolist() == [False, True, True]


def test_to_int_rejects_non_integral_and_garbage():
    s = pd.Series(["7", "1.5", "abc", "", " 12 "], dtype="str")
    out = to_int(s)
    assert out.iloc[0] == 7
    assert out.iloc[4] == 12
    assert out.iloc[1:4].isna().all()


def test_to_float_and_to_date_coerce_invalid_to_missing():
    assert to_float(pd.Series(["3.5", "x"], dtype="str")).isna().tolist() == [False, True]
    dates = to_date(pd.Series(["2025-02-28", "2025-13-45", ""], dtype="str"))
    assert dates.iloc[0].year == 2025
    assert dates.iloc[1:].isna().all()


# --- rule engine -------------------------------------------------------------
def test_partition_first_failing_rule_wins_and_keeps_payload():
    raw = _raw(a=["1", "2"], b=["x", "y"])
    typed = pd.DataFrame({"a": [1, 2]}, index=raw.index)
    part = partition(
        "t",
        raw,
        typed,
        rules=[("rule_one", pd.Series([True, True])), ("rule_two", pd.Series([True, False]))],
    )
    assert part.accepted.empty
    assert part.rejects.columns.tolist() == REJECT_COLUMNS
    assert part.rejects["reject_reason"].tolist() == ["rule_one", "rule_one"]
    assert json.loads(part.rejects["raw_payload"].iloc[0]) == {"a": "1", "b": "x"}


def test_partition_dedupe_keeps_first_occurrence():
    raw = _raw(k=["1", "1", "2"])
    typed = pd.DataFrame({"k": [1, 1, 2]}, index=raw.index)
    part = partition("t", raw, typed, rules=[], dedupe_on="k")
    assert part.accepted["k"].tolist() == [1, 2]
    assert part.rejects["reject_reason"].tolist() == ["duplicate_k"]
    assert part.rejects["source_row_num"].tolist() == [2]


def test_partition_empty_input_is_handled():
    raw = _raw(k=[])
    typed = pd.DataFrame({"k": pd.Series([], dtype="int64")}, index=raw.index)
    part = partition("t", raw, typed, rules=[("r", pd.Series([], dtype=bool))], dedupe_on="k")
    assert part.accepted.empty and part.rejects.empty


# --- entity builders ---------------------------------------------------------
def test_customers_null_id_and_duplicates_rejected_missing_email_kept():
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
    assert part.accepted["email"].isna().iloc[1]  # kept, warning-level only
    assert sorted(part.rejects["reject_reason"]) == ["duplicate_customer_id", "null_customer_id"]


def test_products_reject_non_positive_price():
    raw = _raw(
        product_id=["1", "2", "3"],
        product_name=["p1", "p2", "p3"],
        category=["Software"] * 3,
        list_price=["10.00", "0", "-5"],
    )
    part = build_products(raw)
    assert part.accepted["product_id"].tolist() == [1]
    assert part.rejects["reject_reason"].tolist() == ["invalid_list_price", "invalid_list_price"]


def test_orders_each_rule_fires_with_its_own_reason_and_line_amount():
    # Row numbers (1-based) and the defect each one carries:
    #  1 valid                  2 null customer          3 quantity 0
    #  4 bad date               5 valid                  6 unknown product
    #  7 valid                  8 unknown customer       9 duplicate of order 7
    raw = _raw(
        order_id=["1", "2", "3", "4", "5", "6", "7", "8", "7"],
        customer_id=["1", "", "1", "1", "1", "1", "1", "99", "1"],
        product_id=["10", "10", "10", "10", "10", "11", "10", "10", "10"],
        quantity=["2", "2", "0", "2", "2", "2", "2", "2", "2"],
        unit_price=["5.5"] * 9,
        order_date=["2025-01-01", "2025-01-01", "2025-01-01", "bad", "2025-01-01",
                    "2025-01-01", "2025-01-01", "2025-01-01", "2025-01-01"],
    )
    part = build_orders(raw, pd.Series([1], dtype="int64"), pd.Series([10], dtype="int64"))

    assert part.accepted["order_id"].tolist() == [1, 5, 7]
    assert part.accepted["line_amount"].tolist() == [11.0, 11.0, 11.0]

    reasons = dict(zip(part.rejects["source_row_num"], part.rejects["reject_reason"]))
    assert reasons == {
        2: "null_customer_id",
        3: "non_positive_quantity",
        4: "invalid_order_date",
        6: "unknown_product_id",
        8: "unknown_customer_id",
        9: "duplicate_order_id",
    }
