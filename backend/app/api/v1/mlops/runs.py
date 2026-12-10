"""Forecast runs, latency percentiles, request log, alerts and thresholds config."""

from __future__ import annotations

import uuid

import numpy as np
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import DEFAULT_THRESHOLDS
from app.core import monitor
from app.db import models as m
from app.db import repo
from app.db.session import get_session
from app.deps import Caller, ml_engineer
from app.errors import ApiError
from app.schemas.api import ThresholdsIn

router = APIRouter(tags=["mlops: runs, alerts, config"])


@router.get("/runs")
def runs(limit: int = Query(100, ge=1, le=1000), session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    rows = session.execute(select(m.ForecastRun).order_by(m.ForecastRun.created_at.desc()).limit(limit)).scalars().all()
    lat = np.array([r.latency_ms for r in rows if r.latency_ms is not None])
    reqs = session.execute(select(m.RequestLog).order_by(m.RequestLog.id.desc()).limit(500)).scalars().all()
    errors = [r for r in reqs if r.status >= 500]
    return {
        "runs": [
            {"run_id": r.run_id, "created_at": r.created_at, "model_version": r.model_version, "origin_week": r.origin_week,
             "target_week": r.target_week, "n_series": r.n_series, "latency_ms": r.latency_ms, "status": r.status,
             "requested_by": r.requested_by}
            for r in rows
        ],
        "latency_ms": {p: round(float(np.percentile(lat, q)), 1) for p, q in (("p50", 50), ("p90", 90), ("p99", 99))} if lat.size else {},
        "error_rate": round(len(errors) / len(reqs), 4) if reqs else 0.0,
        "request_log": [
            {"id": r.id, "ts": r.ts, "method": r.method, "path": r.path, "status": r.status, "latency_ms": r.latency_ms, "error": r.error}
            for r in reqs[:100]
        ],
    }


@router.get("/runs/{run_id}/features")
def run_features(run_id: uuid.UUID, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    snaps = session.execute(select(m.FeatureSnapshot).where(m.FeatureSnapshot.run_id == run_id)).scalars().all()
    if not snaps:
        raise ApiError(404, "run_not_found", f"no feature snapshot for run {run_id}")
    return [
        {"feature": s.feature_name, "mean": s.mean, "std": s.std, "min": s.min, "max": s.max, "nan_share": s.nan_share, "n": s.n}
        for s in snaps
    ]


@router.get("/alerts")
def alerts(include_acknowledged: bool = False, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    q = select(m.Alert).order_by(m.Alert.created_at.desc()).limit(500)
    if not include_acknowledged:
        q = q.where(m.Alert.acknowledged.is_(False))
    return [
        {"id": a.id, "created_at": a.created_at, "severity": a.severity, "kind": a.kind, "payload": a.payload, "acknowledged": a.acknowledged}
        for a in session.execute(q).scalars()
    ]


@router.post("/alerts/evaluate")
def evaluate(session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    """Run the built-in alert rules now (they also run after every sales ingestion)."""
    return {"alerts_raised": monitor.evaluate_alerts(session)}


@router.post("/alerts/{alert_id}/ack")
def ack(alert_id: int, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    a = session.get(m.Alert, alert_id)
    if a is None:
        raise ApiError(404, "alert_not_found", f"unknown alert {alert_id}")
    a.acknowledged = True
    session.commit()
    return {"id": a.id, "acknowledged": True}


@router.get("/config")
def get_config(session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    return {"thresholds": monitor.thresholds(session), "defaults": DEFAULT_THRESHOLDS}


@router.put("/config")
def put_config(body: ThresholdsIn, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    current = monitor.thresholds(session)
    current.update(body.model_dump(exclude_none=True))
    repo.set_config(session, monitor.THRESHOLDS_KEY, current)
    return {"thresholds": current}
