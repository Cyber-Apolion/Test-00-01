"""Exactness and strictness of the casting helpers.

These guard against silent corruption: a large identifier must never lose
precision, and a malformed date must never be coerced into a valid one.
"""

import pandas as pd
import pytest

from apolion.layers import build_customers, build_products, to_date, to_float, to_int


def _s(*values) -> pd.Series:
    return pd.Series(list(values), dtype="str")


def test_to_int_keeps_full_precision_for_large_identifiers():
    out = to_int(_s("9007199254740993", "9223372036854775807"))  # 2**53 + 1 and int64 max
    assert out.tolist() == [9007199254740993, 9223372036854775807]
    assert str(out.dtype) == "Int64"


def test_to_int_rejects_out_of_range_and_non_plain_integers():
    out = to_int(_s("9223372036854775808", "1e3", "1,000", "+5", "inf", "nan", "", " 42 "))
    assert out.isna().tolist() == [True, True, True, True, True, True, True, False]
    assert out.iloc[-1] == 42


def test_to_float_rejects_non_finite_values():
    out = to_float(_s("12.5", "inf", "-inf", "nan", "abc", ""))
    assert out.iloc[0] == 12.5
    assert out.iloc[1:].isna().all()


@pytest.mark.parametrize("bad", ["2025-1-1", "2025-01-01 10:00", "01/02/2025", "2024-02-30", "2025-13-45", ""])
def test_to_date_is_strict_iso(bad):
    assert to_date(_s(bad)).isna().all()


def test_to_date_accepts_strict_iso():
    assert to_date(_s("2025-02-28")).iloc[0] == pd.Timestamp("2025-02-28")


def test_non_positive_identifiers_are_rejected_not_accepted():
    customers = pd.DataFrame(
        {
            "customer_id": ["-5", "0", "7"],
            "name": ["a", "b", "c"],
            "email": ["a@x.com", "b@x.com", "c@x.com"],
            "country": ["br", "us", "pt"],
            "signup_date": ["2024-01-01"] * 3,
            "_row_num": [1, 2, 3],
        }
    )
    part = build_customers(customers)
    assert part.accepted["customer_id"].tolist() == [7]
    assert part.rejects["reject_reason"].tolist() == ["non_positive_customer_id", "non_positive_customer_id"]


def test_infinite_price_is_an_invalid_list_price():
    products = pd.DataFrame(
        {
            "product_id": ["1", "2"],
            "product_name": ["p", "q"],
            "category": ["Software", "Software"],
            "list_price": ["inf", "9.99"],
            "_row_num": [1, 2],
        }
    )
    part = build_products(products)
    assert part.accepted["product_id"].tolist() == [2]
    assert part.rejects["reject_reason"].tolist() == ["invalid_list_price"]


def test_missing_optional_customer_fields_are_kept_as_warnings_not_rejects():
    customers = pd.DataFrame(
        {
            "customer_id": ["1"],
            "name": ["   "],
            "email": [""],
            "country": ["BR"],
            "signup_date": ["not-a-date"],
            "_row_num": [1],
        }
    )
    part = build_customers(customers)
    assert len(part.accepted) == 1 and part.rejects.empty
    row = part.accepted.iloc[0]
    assert pd.isna(row["name"]) and pd.isna(row["email"]) and pd.isna(row["signup_date"])
