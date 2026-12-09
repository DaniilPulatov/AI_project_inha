"""Training-distribution summary (feature_reference) used for drift detection."""

from __future__ import annotations

import pandas as pd
from app.core import drift
from app.core.features import CAT_COLS


def reference_rows(version: str, table: pd.DataFrame, feature_list: list[str]) -> list[dict]:
    """One row per numeric feature plus target_log."""
    rows = []
    for name in [f for f in feature_list if f not in CAT_COLS] + ["target_log"]:
        stats = drift.reference_stats(table[name].to_numpy(dtype=float))
        rows.append({"model_version": version, "feature_name": name, **stats})
    return rows
