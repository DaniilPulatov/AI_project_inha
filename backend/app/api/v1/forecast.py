"""User API: create forecasts, read them back, download CSV."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

import pandas as pd
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.forecasting import FORECAST_ERRORS, run_forecast
from app.core.predictor import ForecastError
from app.db import models as m
from app.db.session import get_session
from app.deps import Caller, caller
from app.errors import ApiError
from app.schemas.api import ForecastRequest, ForecastRunOut

router = APIRouter(tags=["forecast"])


def run_out(run: m.ForecastRun, items: list[m.Prediction] | None = None, **extra) -> dict:
    return {
        "run_id": str(run.run_id), "created_at": run.created_at.isoformat(), "model_version": run.model_version,
        "origin_week": run.origin_week, "target_week": run.target_week, "n_series": run.n_series,
        "latency_ms": run.latency_ms, "status": run.status, "requested_by": run.requested_by,
        "items": [
            {"store_nbr": p.store_nbr, "family": p.family, "target_week": p.target_week, "prediction": round(p.prediction, 2),
             "naive_prediction": None if p.naive_prediction is None else round(p.naive_prediction, 2),
             "lower": None if p.lower is None else round(p.lower, 2), "upper": None if p.upper is None else round(p.upper, 2)}
            for p in (items or [])
        ],
        **extra,
    }


def get_run(session: Session, run_id: str) -> m.ForecastRun:
    try:
        rid = uuid.UUID(run_id)
    except ValueError as e:
        raise ApiError(422, "bad_run_id", "run_id must be a UUID") from e
    run = session.get(m.ForecastRun, rid)
    if run is None:
        raise ApiError(404, "run_not_found", f"no forecast run {run_id}")
    return run


def run_items(session: Session, run: m.ForecastRun) -> list[m.Prediction]:
    q = select(m.Prediction).where(m.Prediction.run_id == run.run_id).order_by(m.Prediction.store_nbr, m.Prediction.family)
    return list(session.execute(q).scalars())


@router.post("/forecast", response_model=ForecastRunOut)
def create_forecast(req: ForecastRequest, session: Session = Depends(get_session), who: Caller = Depends(caller)):
    series = None if req.series is None else [s.model_dump() for s in req.series]
    try:
        run, skipped, reused = run_forecast(session, req.origin_week, series, who.name)
    except ForecastError as e:
        FORECAST_ERRORS.labels(e.code).inc()
        raise
    return run_out(run, run_items(session, run), reused=reused, skipped=skipped)


@router.get("/forecast/{run_id}", response_model=ForecastRunOut)
def read_forecast(run_id: str, format: Literal["json", "csv"] = "json", session: Session = Depends(get_session), _: Caller = Depends(caller)):
    run = get_run(session, run_id)
    out = run_out(run, run_items(session, run))
    if format == "csv":
        csv = pd.DataFrame(out["items"]).to_csv(index=False)
        return Response(csv, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="forecast_{run_id}.csv"'})
    return out


@router.get("/forecast")
def list_forecasts(
    store_nbr: int | None = None,
    family: str | None = None,
    start: date | None = Query(None, description="target_week >= start"),
    end: date | None = Query(None, description="target_week <= end"),
    model_version: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    session: Session = Depends(get_session),
    _: Caller = Depends(caller),
):
    """Run history; with store_nbr/family also the matching predictions."""
    q = select(m.ForecastRun).order_by(m.ForecastRun.created_at.desc()).limit(limit)
    if start:
        q = q.where(m.ForecastRun.target_week >= start)
    if end:
        q = q.where(m.ForecastRun.target_week <= end)
    if model_version:
        q = q.where(m.ForecastRun.model_version == model_version)
    runs = list(session.execute(q).scalars())
    out = []
    for r in runs:
        items = []
        if store_nbr is not None or family is not None:
            pq = select(m.Prediction).where(m.Prediction.run_id == r.run_id)
            if store_nbr is not None:
                pq = pq.where(m.Prediction.store_nbr == store_nbr)
            if family is not None:
                pq = pq.where(m.Prediction.family == family)
            items = list(session.execute(pq).scalars())
        out.append(run_out(r, items))
    return {"runs": out}
