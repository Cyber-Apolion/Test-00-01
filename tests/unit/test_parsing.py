"""Exact, strict parsers. These guard against silent corruption of identifiers and money."""

import pytest

from apolion.parsing import INT64_MAX, clean_text, parse_cents, parse_date, parse_int


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7", 7),
        (" 42 ", 42),
        ("-5", -5),
        ("0", 0),
        ("9007199254740993", 9007199254740993),  # 2**53 + 1: float would corrupt it
        (str(INT64_MAX), INT64_MAX),
    ],
)
def test_parse_int_is_exact(raw, expected):
    assert parse_int(raw) == expected


@pytest.mark.parametrize("raw", ["", "  ", "1.5", "1e3", "1,000", "+5", "inf", "nan", "abc", "9223372036854775808", None])
def test_parse_int_rejects_anything_not_a_plain_int64(raw):
    assert parse_int(raw) is None


@pytest.mark.parametrize(
    ("raw", "cents"),
    [("12", 1200), ("12.5", 1250), ("12.50", 1250), ("0.01", 1), ("-3.20", -320), ("007.00", 700)],
)
def test_parse_cents_is_exact_integer_cents(raw, cents):
    assert parse_cents(raw) == cents


@pytest.mark.parametrize("raw", ["12.345", "1e2", "inf", "nan", "", "12,50", "1.", ".5"])
def test_parse_cents_rejects_what_cannot_be_exact_cents(raw):
    assert parse_cents(raw) is None


def test_parse_cents_keeps_sign_so_a_rule_can_reject_it():
    assert parse_cents("-5") == -500


@pytest.mark.parametrize(("raw", "iso"), [("2025-02-28", "2025-02-28"), ("2024-02-29", "2024-02-29"), (" 2025-01-01 ", "2025-01-01")])
def test_parse_date_accepts_strict_existing_dates(raw, iso):
    assert parse_date(raw) == iso


@pytest.mark.parametrize(
    "raw",
    ["2025-1-1", "2025-01-01 10:00", "01/02/2025", "2024-02-30", "2025-13-45", "2023-02-29", "", "20250101"],
)
def test_parse_date_rejects_non_strict_or_nonexistent_dates(raw):
    assert parse_date(raw) is None


def test_clean_text_strips_and_blanks_become_none():
    assert clean_text("  Ana ") == "Ana"
    assert clean_text("   ") is None
    assert clean_text(None) is None
