"""Feature logic: notebook equivalence, training/serving parity, no leakage."""

from __future__ import annotations

import notebook_reference as NB
import numpy as np
import pandas as pd
import pytest
from app.core import features as F
from app.core.predictor import build_target_rows

# Columns deliberately changed vs the notebook (see the features.py docstring).
CHANGED = {"series_age", "holiday_prev_week", "holiday_next_week"}


@pytest.fixture(scope="module")
def table(raw):
    weekly = F.weekly_from_daily(raw.daily)
    return F.make_features(weekly, raw.holidays, raw.oil, raw.stores)


def test_feature_columns_have_no_target():
    cols = F.feature_columns()
    assert "sales" not in cols and "target_log" not in cols
    assert len(cols) == len(set(cols))


def test_matches_notebook(raw, table):
    """Unchanged columns equal the notebook pipeline (notebook oil column name)."""
    oil_nb = raw.oil.rename(columns={"price": "dcoilwtico"})
    nb = NB.prepare_weekly_set(raw.daily, raw.holidays, raw.stores, oil_nb).sort_values(F.KEY + ["date"]).reset_index(drop=True)
    assert len(nb) == len(table)
    for col in [c for c in F.feature_columns() if c not in CHANGED] + ["sales", "target_log"]:
        a, b = nb[col].to_numpy(), table[col].to_numpy()
        if a.dtype.kind in "fiu" or b.dtype.kind in "fiu":
            assert np.allclose(a.astype(float), b.astype(float), equal_nan=True), col
        else:
            assert (a == b).all(), col
    # neighbour weeks: equal wherever the notebook had a neighbour row
    for col in ("holiday_prev_week", "holiday_next_week"):
        ok = nb[col].notna()
        assert np.allclose(nb.loc[ok, col], table.loc[ok, col]), col


def test_parity_history_window_vs_training_table(raw, table, stub_artifact):
    """Serving features from a HISTORY_WEEKS window == training-table features."""
    artifact, _ = stub_artifact
    weekly = F.weekly_from_daily(raw.daily)
    series = weekly[F.KEY].drop_duplicates()
    complete = table[table["is_complete"]]
    for target in sorted(complete["date"].unique())[-3:]:
        target = pd.Timestamp(target)
        rows = build_target_rows(artifact, weekly, raw.holidays, raw.oil, raw.stores,
                                 F.store_open_weeks(weekly), series, target)
        ref = F.set_categories(table[table["date"] == target], artifact["categories"]).reset_index(drop=True)
        feats = [c for c in artifact["feature_list"] if c not in F.CAT_COLS]
        assert np.allclose(rows[feats].to_numpy(float), ref[feats].to_numpy(float), equal_nan=True), target


def test_no_leakage_target_week_sales(raw):
    """Changing the target week's sales must not change its features."""
    weekly = F.weekly_from_daily(raw.daily)
    target = weekly["date"].iloc[-10]
    a = F.make_features(weekly, raw.holidays, raw.oil, raw.stores)
    w2 = weekly.copy()
    w2.loc[w2["date"] == target, "sales"] *= 50
    b = F.make_features(w2, raw.holidays, raw.oil, raw.stores)
    feats = [c for c in F.feature_columns() if c not in F.CAT_COLS]
    ra, rb = a[a["date"] == target][feats], b[b["date"] == target][feats]
    assert np.allclose(ra.to_numpy(float), rb.to_numpy(float), equal_nan=True)


def test_oil_never_backfilled_into_future(raw):
    weekly = F.weekly_from_daily(raw.daily, end=pd.Timestamp("2017-10-01"))
    out = F.make_features(weekly, raw.holidays, raw.oil, raw.stores)
    last_oil_week = F.week_end(pd.Series([raw.oil["date"].max()]))[0]
    future = out[out["date"] > last_oil_week + pd.Timedelta(weeks=1)]
    assert future["oil_mean_lag1"].isna().all()


def test_incomplete_and_christmas_weeks(raw):
    weekly = F.weekly_from_daily(raw.daily)
    xmas = weekly[weekly["date"] == pd.Timestamp("2016-12-25")]
    assert xmas["is_complete"].all() and (xmas["n_days"] == 6).all()
    assert not weekly[weekly["date"] == weekly["date"].max()]["is_complete"].any()  # partial last week


def test_categories_from_artifact_not_batch():
    df = pd.DataFrame({"store_nbr": [2], "family": ["DAIRY"]})
    out = F.set_categories(df, {"store_nbr": [1, 2, 3], "family": ["BEVERAGES", "DAIRY"]})
    assert list(out["store_nbr"].cat.categories) == [1, 2, 3]
    assert out["family"].cat.codes.iloc[0] == 1


def test_predict_sales_handles_both_target_transforms():
    """Tweedie artifacts predict sales; older log1p artifacts predict log1p(sales)."""
    from app.core.predictor import predict_sales

    class Fixed:
        def __init__(self, out):
            self.out = np.asarray(out, dtype=float)

        def predict(self, X):
            return self.out

    X = pd.DataFrame({"x": [0, 0, 0]})
    sales, log = predict_sales({"model": Fixed([0.0, 9.0, -1.0]), "target_transform": "none"}, X)
    assert np.allclose(sales, [0, 9, 0]) and np.allclose(log, np.log1p([0, 9, 0]))
    sales, log = predict_sales({"model": Fixed(np.log1p([0.0, 9.0])), "target_transform": "log1p"}, X)
    assert np.allclose(sales, [0, 9]) and np.allclose(log, np.log1p([0, 9]))
    assert np.allclose(predict_sales({"model": Fixed([np.log1p(4.0)])}, X)[0], [4])  # missing key = log1p
