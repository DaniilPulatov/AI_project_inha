"""Evaluate artifacts on a holdout of the training table (candidate vs champion vs naive)."""

from __future__ import annotations

import numpy as np
import pandas as pd
from app.core import features as F
from app.core import metrics
from app.core.predictor import predict_sales


def predict_table(artifact: dict, rows: pd.DataFrame) -> np.ndarray:
    """Raw-scale predictions for rows of the training table."""
    X = F.set_categories(rows, artifact["categories"])[artifact["feature_list"]]
    return predict_sales(artifact, X)[0]


def holdout_frame(table: pd.DataFrame, weeks: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(history before the holdout, last `weeks` weeks) of a training table."""
    start = table["date"].max() - pd.Timedelta(weeks=weeks - 1)
    return table[table["date"] < start], table[table["date"] >= start]


def evaluate_artifact(artifact: dict, holdout: pd.DataFrame, scale: pd.DataFrame | None) -> dict:
    df = holdout[F.KEY + ["sales"]].copy()
    df["prediction"] = predict_table(artifact, holdout)
    df["naive_prediction"] = np.expm1(holdout["sales_lag_1"].fillna(0))  # last week's sales
    return metrics.evaluate(df, scale)


def compare(artifacts: dict[str, dict], table: pd.DataFrame, weeks: int = 8) -> dict:
    """Same holdout, same MASE scale (from the weeks before the holdout) for every model."""
    history, holdout = holdout_frame(table, weeks)
    scale = metrics.mase_scale(history)
    out = {name: evaluate_artifact(a, holdout, scale) for name, a in artifacts.items()}
    any_result = next(iter(out.values()), {})
    out["naive"] = {k.removeprefix("naive_"): v for k, v in any_result.items() if k.startswith("naive_")}
    out["holdout"] = {"start": str(holdout["date"].min().date()), "end": str(holdout["date"].max().date()), "weeks": weeks}
    return out
