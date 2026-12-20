"""Ordered, first-failure validation rules.

A row receives the reason of the first rule it fails, so reject counts are
deterministic and each defect maps to exactly one reason (ADR-003). Rejected
rows keep their raw values as JSON, so no row is ever dropped silently (ADR-005).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pandas as pd

META_PREFIX = "_"
REJECT_COLUMNS = ["table_name", "source_row_num", "reject_reason", "raw_payload"]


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

    ``rules`` is an ordered list of ``(reason, failing_mask)``. If ``dedupe_on`` is
    given, a later occurrence of a key that is already accepted is rejected as
    ``duplicate_<key>``; the first occurrence wins.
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
    payloads = [json.dumps(r, sort_keys=True, default=str) for r in raw.loc[rej_idx, data_cols].to_dict("records")]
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
