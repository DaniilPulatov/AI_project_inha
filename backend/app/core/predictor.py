"""Serving: champion model + feature pipeline -> weekly forecasts.

predict_frame() is pure (no DB) so tests can prove it equals the training table.
Predictor wraps it with DB loading, input checks and a hot-reloaded champion.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.core import features as F
from app.core import registry
from app.db import models as m
from app.db import repo


class ForecastError(Exception):
    """Raised for requests that cannot be served; mapped to an HTTP error."""

    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


@dataclass
class ForecastResult:
    model_version: str
    origin_week: date
    target_week: date
    items: pd.DataFrame  # store_nbr, family, prediction, prediction_log, naive_prediction, lower, upper
    features: pd.DataFrame  # model input rows (for snapshots / feature store / explain)
    skipped: list[dict] = field(default_factory=list)


# --------------------------------------------------------------------------- pure part
def build_target_rows(
    artifact: dict,
    weekly: pd.DataFrame,
    holidays: pd.DataFrame,
    oil: pd.DataFrame,
    stores: pd.DataFrame,
    store_open: pd.Series,
    series: pd.DataFrame,
    target_week: pd.Timestamp,
) -> pd.DataFrame:
    """Feature rows for target_week, one per series, aligned to the artifact."""
    H = artifact["H"]
    start = target_week - pd.Timedelta(weeks=F.HISTORY_WEEKS)
    window = weekly[(weekly["date"] >= start) & (weekly["date"] <= target_week)]
    grid = F.complete_grid(window, series=series, start=start, end=target_week)
    grid.loc[grid["date"] == target_week, "sales"] = np.nan  # the week being predicted is unknown
    feats = F.make_features(grid, holidays, oil, stores, store_open=store_open, H=H)
    rows = feats[feats["date"] == target_week].reset_index(drop=True)
    rows = F.set_categories(rows, artifact["categories"])
    origin = target_week - pd.Timedelta(weeks=H)
    last = grid[grid["date"] == origin].set_index(F.KEY)["sales"]
    rows["naive_prediction"] = [last.get((s, f), np.nan) for s, f in zip(rows["store_nbr"].astype(int), rows["family"].astype(str))]
    return rows


def predict_sales(artifact: dict, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(sales, log1p(sales)) predicted by the artifact's model.

    target_transform "log1p": the model predicts log1p(sales) (older artifacts).
    target_transform "none": the model predicts sales directly (Tweedie objective).
    """
    raw = artifact["model"].predict(X)
    if artifact.get("target_transform", "log1p") == "log1p":
        return np.clip(np.expm1(raw), 0, None), raw
    sales = np.clip(raw, 0, None)
    return sales, np.log1p(sales)


def predict_rows(artifact: dict, rows: pd.DataFrame) -> pd.DataFrame:
    X = rows[artifact["feature_list"]]
    pred, pred_log = predict_sales(artifact, X)
    out = pd.DataFrame({
        "store_nbr": rows["store_nbr"].astype(int).to_numpy(),
        "family": rows["family"].astype(str).to_numpy(),
        "prediction_log": pred_log,
        "prediction": pred,
        "naive_prediction": rows["naive_prediction"].to_numpy(dtype=float),
    })
    q = artifact.get("interval_quantiles")  # {family: [q10, q90]} of log residuals on validation
    if q:
        lo = out["family"].map(lambda f: q.get(f, [np.nan, np.nan])[0]).astype(float)
        hi = out["family"].map(lambda f: q.get(f, [np.nan, np.nan])[1]).astype(float)
        # the band always contains the point forecast
        out["lower"] = np.minimum(np.clip(np.expm1(pred_log + lo), 0, None), out["prediction"])
        out["upper"] = np.maximum(np.clip(np.expm1(pred_log + hi), 0, None), out["prediction"])
    else:
        out["lower"] = out["upper"] = np.nan
    return out


def explain_rows(artifact: dict, rows: pd.DataFrame, top: int = 8) -> list[dict]:
    """LightGBM pred_contrib (SHAP values on the model's raw score scale: log1p(sales) for
    log1p artifacts, log(sales) for Tweedie ones) per row, top drivers first."""
    X = rows[artifact["feature_list"]]
    contrib = artifact["model"].predict(X, pred_contrib=True)
    out = []
    for i in range(len(rows)):
        c = pd.Series(contrib[i, :-1], index=artifact["feature_list"])
        order = c.abs().sort_values(ascending=False).index[:top]
        out.append({
            "store_nbr": int(rows["store_nbr"].iloc[i]),
            "family": str(rows["family"].iloc[i]),
            "base_value": float(contrib[i, -1]),
            "drivers": [{"feature": f, "value": _num(X[f].iloc[i]), "contribution": float(c[f])} for f in order],
        })
    return out


def _num(v: Any) -> Any:
    if isinstance(v, (int, float, np.integer, np.floating)):
        return None if pd.isna(v) else float(v)
    return str(v)


# --------------------------------------------------------------------------- DB-backed predictor
class Predictor:
    """Caches artifacts; the champion is re-read from the DB on each call (cheap
    query), so a promotion takes effect without a restart."""

    def __init__(self) -> None:
        self._cache: dict[str, dict] = {}
        self._lock = threading.Lock()

    def artifact(self, session: Session, version: str | None = None) -> dict:
        row = registry.champion(session) if version is None else session.get(m.ModelVersion, version)
        if row is None:
            raise ForecastError(503, "no_model", "no champion model registered; train one and promote it")
        with self._lock:
            if row.version not in self._cache:
                self._cache[row.version] = registry.load_artifact(row.artifact_path)
            return self._cache[row.version]

    def resolve_series(self, session: Session, artifact: dict, series: list[dict] | None) -> tuple[pd.DataFrame, list[dict]]:
        cats = artifact["categories"]
        known_store, known_fam = set(cats["store_nbr"]), set(cats["family"])
        if series is None:
            all_s = repo.all_series(session)
            ok = all_s["store_nbr"].isin(known_store) & all_s["family"].isin(known_fam)
            skipped = all_s[~ok].to_dict("records")
            return all_s[ok].reset_index(drop=True), [{**s, "reason": "unknown to the model"} for s in skipped]
        req = pd.DataFrame(series, columns=F.KEY).drop_duplicates()
        unknown = req[~(req["store_nbr"].isin(known_store) & req["family"].isin(known_fam))]
        if len(unknown):
            raise ForecastError(422, "unknown_series", "series not known to the model", unknown.to_dict("records"))
        have = repo.all_series(session)
        missing = req.merge(have, on=F.KEY, how="left", indicator=True)
        missing = missing[missing["_merge"] == "left_only"][F.KEY]
        if len(missing):
            raise ForecastError(422, "unknown_series", "series have no history", missing.to_dict("records"))
        return req.reset_index(drop=True), []

    def forecast(self, session: Session, origin_week: date | None, series: list[dict] | None, version: str | None = None) -> ForecastResult:
        artifact = self.artifact(session, version)
        origin = origin_week or repo.latest_complete_week(session)
        if origin is None:
            raise ForecastError(409, "no_data", "no complete week of sales data in the database")
        origin = pd.Timestamp(origin)
        if origin.day_of_week != 6:
            raise ForecastError(422, "bad_origin", "origin_week must be a Sunday (week end)", {"origin_week": str(origin.date())})
        target = origin + pd.Timedelta(weeks=artifact["H"])
        keys, skipped = self.resolve_series(session, artifact, series)

        start = target - pd.Timedelta(weeks=F.HISTORY_WEEKS)
        weekly = repo.load_weekly(session, start.date(), target.date(), series=keys)
        at_origin = weekly[weekly["date"] == origin].set_index(F.KEY)["is_complete"]
        status = [bool(at_origin.get((s, f), False)) for s, f in keys[F.KEY].itertuples(index=False)]
        bad = keys[~np.array(status, dtype=bool)]
        if len(bad):
            raise ForecastError(
                409, "incomplete_origin_week", f"origin week {origin.date()} is missing or incomplete for {len(bad)} series",
                {"origin_week": str(origin.date()), "series": bad.head(50).to_dict("records"), "n_series": int(len(bad))},
            )

        rows = build_target_rows(
            artifact, weekly, repo.load_holidays(session), repo.load_oil(session), repo.load_stores(session),
            repo.store_open(session), keys, target,
        )
        items = predict_rows(artifact, rows)
        return ForecastResult(artifact["version"], origin.date(), target.date(), items, rows, skipped)


predictor = Predictor()
