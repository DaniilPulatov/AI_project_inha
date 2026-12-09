"""Accuracy metrics. Pure functions (no DB) so the monitoring service can import them.

All accuracy metrics use the raw sales scale; RMSLE uses log1p values.
wape / mase_scale / mase come from the project notebook unchanged.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

KEY = ("store_nbr", "family")
MIN_SCALE = 0.5  # series whose naive training error is below this are skipped for MASE


def wape(y_true, y_pred) -> float:
    """sum|y - yhat| / sum|y|."""
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float(np.abs(y_true - y_pred).sum() / np.abs(y_true).sum())


def bias(y_true, y_pred) -> float:
    """(sum yhat - sum y) / sum y. Positive = over-forecast."""
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    return float((y_pred.sum() - y_true.sum()) / y_true.sum())


def rmsle(y_true, y_pred) -> float:
    """RMSE between log1p(actual) and log1p(prediction) (inputs on the raw scale)."""
    y_true = np.log1p(np.clip(np.asarray(y_true, dtype=float), 0, None))
    y_pred = np.log1p(np.clip(np.asarray(y_pred, dtype=float), 0, None))
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def mase_scale(train_df: pd.DataFrame, key=KEY, target: str = "sales", m: int = 1) -> pd.DataFrame:
    """Per-series MAE of the naive forecast y[t] vs y[t-m] on the TRAINING data only."""
    key = list(key)
    d = train_df.sort_values(key + ["date"]).copy()
    d["naive_err"] = (d[target] - d.groupby(key, observed=True)[target].shift(m)).abs()
    return d.groupby(key, observed=True)["naive_err"].mean().rename("scale").reset_index()


def mase(val_df: pd.DataFrame, y_pred, scale_df: pd.DataFrame, key=KEY, target: str = "sales", eps: float = 1e-8, agg: str = "mean") -> float:
    """MASE. agg='mean' averages per-series MASE; 'median' takes their median;
    'pooled' is one global ratio sum(MAE) / sum(scale). Series with a scale <= eps
    (constant or too short history) are skipped."""
    per_series = mase_per_series(val_df, y_pred, scale_df, key, target)
    per_series = per_series[per_series["scale"] > eps]
    if agg == "mean":
        return float(per_series["mase"].mean())
    if agg == "median":
        return float(per_series["mase"].median())
    return float(per_series["abs_err"].sum() / per_series["scale"].sum())


def mase_per_series(val_df: pd.DataFrame, y_pred, scale_df: pd.DataFrame, key=KEY, target: str = "sales") -> pd.DataFrame:
    key = list(key)
    d = _plain_keys(val_df[key])
    d["abs_err"] = np.abs(val_df[target].to_numpy(dtype=float) - np.asarray(y_pred, dtype=float))
    per_series = d.groupby(key)["abs_err"].mean().reset_index()
    per_series = per_series.merge(_plain_keys(scale_df), on=key, how="left")
    per_series["mase"] = per_series["abs_err"] / per_series["scale"]
    return per_series


def _plain_keys(df: pd.DataFrame) -> pd.DataFrame:
    """Categorical vs plain key dtypes must not break merges: use int / str."""
    out = df.copy()
    out["store_nbr"] = out["store_nbr"].astype(int)
    out["family"] = out["family"].astype(str)
    return out.reset_index(drop=True)


def relative_mase(y_true, y_pred, y_naive) -> float:
    """Model MAE / naive MAE on the SAME window. Below 1 = better than 'same as last week'."""
    y_true = np.asarray(y_true, dtype=float)
    mae_model = np.abs(y_true - np.asarray(y_pred, dtype=float)).mean()
    mae_naive = np.abs(y_true - np.asarray(y_naive, dtype=float)).mean()
    return float(mae_model / mae_naive) if mae_naive > 0 else float("nan")


def evaluate(df: pd.DataFrame, scale_df: pd.DataFrame | None = None, min_scale: float = MIN_SCALE) -> dict:
    """Full metric set for a frame with columns store_nbr, family, sales (actual),
    prediction, naive_prediction (all raw scale).

    MASE skips series with a training scale below min_scale (reported as n_skipped).
    """
    y, yhat, naive = df["sales"], df["prediction"], df["naive_prediction"]
    out = {
        "n_rows": int(len(df)),
        "n_series": int(df[list(KEY)].drop_duplicates().shape[0]),
        "wape": wape(y, yhat),
        "bias": bias(y, yhat),
        "rmsle": rmsle(y, yhat),
        "rel_mase": relative_mase(y, yhat, naive),
        "naive_wape": wape(y, naive),
        "naive_rmsle": rmsle(y, naive),
    }
    if scale_df is not None:
        ps = mase_per_series(df, yhat, scale_df)
        ps_naive = mase_per_series(df, naive, scale_df)
        ok = ps["scale"] >= min_scale
        out.update(
            mase=float(ps.loc[ok, "mase"].mean()),
            mase_median=float(ps.loc[ok, "mase"].median()),
            mase_pooled=float(ps.loc[ok, "abs_err"].sum() / ps.loc[ok, "scale"].sum()),
            naive_mase=float(ps_naive.loc[ok, "mase"].mean()),
            n_mase_skipped=int((~ok).sum()),
        )
    return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in out.items()}
