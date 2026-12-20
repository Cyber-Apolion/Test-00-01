"""The ordered rule engine: first failure wins, dedupe keeps the first, payloads are kept."""

import json

import pandas as pd

from apolion.rules import REJECT_COLUMNS, partition


def _raw(**cols) -> pd.DataFrame:
    df = pd.DataFrame({k: [str(x) for x in v] for k, v in cols.items()})
    df["_row_num"] = range(1, len(df) + 1)
    df["_batch_id"] = "test"
    return df


def test_first_failing_rule_wins_and_payload_is_kept():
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


def test_dedupe_keeps_the_first_occurrence_only():
    raw = _raw(k=["1", "1", "2"])
    typed = pd.DataFrame({"k": [1, 1, 2]}, index=raw.index)
    part = partition("t", raw, typed, rules=[], dedupe_on="k")
    assert part.accepted["k"].tolist() == [1, 2]
    assert part.rejects["reject_reason"].tolist() == ["duplicate_k"]
    assert part.rejects["source_row_num"].tolist() == [2]


def test_missing_values_in_a_rule_mask_are_treated_as_not_failing():
    raw = _raw(k=["1", "2"])
    typed = pd.DataFrame({"k": pd.array([1, None], dtype="Int64")}, index=raw.index)
    part = partition("t", raw, typed, rules=[("big", typed["k"] > 0)])
    assert part.rejects["source_row_num"].tolist() == [1]  # the <NA> row is not flagged by this rule
    assert part.accepted["k"].isna().all()


def test_empty_input_produces_empty_partitions():
    raw = _raw(k=[])
    typed = pd.DataFrame({"k": pd.Series([], dtype="int64")}, index=raw.index)
    part = partition("t", raw, typed, rules=[("r", pd.Series([], dtype=bool))], dedupe_on="k")
    assert part.accepted.empty and part.rejects.empty
    assert part.rejects.columns.tolist() == REJECT_COLUMNS
