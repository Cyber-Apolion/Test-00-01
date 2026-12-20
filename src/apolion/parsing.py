"""Exact, strict parsers for source values.

Every function takes one raw text value and returns a Python value or ``None``.
No function uses floating-point arithmetic, so identifiers and money are exact
(ADR-011, ADR-015).
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

INT64_MIN, INT64_MAX = -(2**63), 2**63 - 1
_INT_RE = re.compile(r"-?\d+")
_CENTS_RE = re.compile(r"-?\d+(\.\d{1,2})?")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def clean_text(value) -> str | None:
    """Strip whitespace. Blank or non-text values become None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def parse_int(value) -> int | None:
    """Plain decimal integer within the int64 range. Anything else is None."""
    text = clean_text(value)
    if text is None or not _INT_RE.fullmatch(text):
        return None
    number = int(text)
    return number if INT64_MIN <= number <= INT64_MAX else None


def parse_cents(value) -> int | None:
    """Decimal money amount with at most two decimal places, as integer cents.

    ``"12.5"`` becomes 1250 and ``"12.345"`` becomes None, because it cannot be
    represented exactly in cents. The sign is kept so that a rule can reject
    non-positive values with a precise reason.
    """
    text = clean_text(value)
    if text is None or not _CENTS_RE.fullmatch(text):
        return None
    cents = int(Decimal(text) * 100)  # exact: at most two decimal places
    return cents if INT64_MIN <= cents <= INT64_MAX else None


def parse_date(value) -> str | None:
    """Return the ISO date (YYYY-MM-DD) for a strict, existing calendar date, else None."""
    text = clean_text(value)
    if text is None or not _DATE_RE.fullmatch(text):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None
