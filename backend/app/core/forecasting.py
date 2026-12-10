"""Forecast use-case: predict, then persist run + predictions + feature facts.

The API only writes facts (what was predicted, by which model, from which
features); monitoring reads them later.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from datetime import date

import numpy as np
import pandas as pd
from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import build_features, hooks
from app.core import features as F
from app.core.predictor import predictor
from app.db import models as m
from app.db import repo

log = logging.getLogger(__name__)

FORECAST_LATENCY = Histogram("forecast_latency_seconds", "Time to produce one forecast run")
FORECAST_SERIES = Gauge("forecast_n_series", "Series in the latest forecast run")
FORECAST_ERRORS = Counter("forecast_errors_total", "Failed forecast requests", ["code"])
FEATURE_NAN = Gauge("feature_nan_share", "NaN share per feature in the latest run", ["feature"])
MODEL_INFO = Gauge("model_version_info", "Champion model used by the latest run", ["version"])


def series_hash(keys: pd.DataFrame) -> str:
    rows = sorted(f"{int(s)}|{f}" for s, f in keys[F.KEY].itertuples(index=False))
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def feature_snapshot(rows: pd.DataFrame, feature_list: list[str]) -> list[dict]:
    out = []
    for name in feature_list:
        if name in F.CAT_COLS:
            continue
        v = rows[name].to_numpy(dtype=float)
        ok = v[~np.isnan(v)]
        out.append({
            "feature_name": name, "n": int(v.size), "nan_share": float(np.isnan(v).mean()) if v.size else 0.0,
            "mean": float(ok.mean()) if ok.size else None, "std": float(ok.std()) if ok.size else None,
            "min": float(ok.min()) if ok.size else None, "max": float(ok.max()) if ok.size else None,
        })
    return out


def run_forecast(session: Session, origin_week: date | None, series: list[dict] | None, requested_by: str) -> tuple[m.ForecastRun, list[dict], bool]:
    """Returns (run, skipped series, reused). Idempotent for the same
    (origin week, model version, series set): the stored run is returned."""
    t0 = time.perf_counter()
    artifact = predictor.artifact(session)
    keys, skipped = predictor.resolve_series(session, artifact, series)
    origin = origin_week or repo.latest_complete_week(session)
    h = series_hash(keys)
    if origin is not None:
        existing = session.execute(
            select(m.ForecastRun).where(
                m.ForecastRun.origin_week == origin, m.ForecastRun.model_version == artifact["version"],
                m.ForecastRun.series_hash == h, m.ForecastRun.status == "ok",
            )
        ).scalars().first()
        if existing is not None:
            return existing, skipped, True

    result = predictor.forecast(session, origin, keys.to_dict("records"))
    latency = (time.perf_counter() - t0) * 1000
    run = m.ForecastRun(
        run_id=uuid.uuid4(), model_version=result.model_version, origin_week=result.origin_week,
        target_week=result.target_week, n_series=len(result.items), latency_ms=round(latency, 1),
        status="ok", requested_by=requested_by, series_hash=h,
    )
    session.add(run)
    session.flush()
    items = result.items.assign(run_id=run.run_id, target_week=result.target_week)
    repo.upsert(session, m.Prediction, repo.df_records(items), ["run_id", "store_nbr", "family"])
    snaps = feature_snapshot(result.features, artifact["feature_list"])
    repo.upsert(session, m.FeatureSnapshot, [{**s, "run_id": run.run_id} for s in snaps], ["run_id", "feature_name"])
    build_features.write_feature_rows(session, result.features)  # materialise target-week features
    session.commit()

    FORECAST_LATENCY.observe(latency / 1000)
    FORECAST_SERIES.set(len(result.items))
    MODEL_INFO.clear()
    MODEL_INFO.labels(result.model_version).set(1)
    for s in snaps:
        FEATURE_NAN.labels(s["feature_name"]).set(s["nan_share"])
    log.info("forecast stored", extra={"run_id": str(run.run_id), "model_version": run.model_version, "latency_ms": run.latency_ms, "n_series": run.n_series})
    hooks.emit("after_forecast", {"run_id": str(run.run_id), "model_version": run.model_version, "target_week": str(run.target_week), "n_series": run.n_series})
    return run, skipped, False
