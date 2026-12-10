"""Accuracy and bias over time (reads metrics_weekly)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import monitor, registry
from app.db.session import get_session
from app.deps import Caller, ml_engineer, rate_limit
from app.schemas.api import RecomputeRequest

router = APIRouter(prefix="/metrics", tags=["mlops: metrics"])


def _records(df) -> list[dict]:
    return [] if df.empty else df.assign(week=df["week"].astype(str)).to_dict("records")


@router.get("/accuracy")
def accuracy(
    model_version: str | None = None,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    scope: Literal["all", "store", "family"] = "all",
    key: str | None = None,
    session: Session = Depends(get_session),
    _: Caller = Depends(ml_engineer),
):
    """Weekly WAPE, MASE, relative MASE, RMSLE and bias. With no model_version: the champion."""
    version = model_version or getattr(registry.champion(session), "version", None)
    df = monitor.accuracy(session, version, start, end, scope, key)
    champ = registry.champion(session)
    return {"model_version": version, "scope": scope, "rows": _records(df),
            "val_wape": (champ.val_metrics or {}).get("wape") if champ else None,
            "thresholds": monitor.thresholds(session)}


@router.get("/bias")
def bias(model_version: str | None = None, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    """Relative bias per week and per family: (sum forecast - sum actual) / sum actual."""
    version = model_version or getattr(registry.champion(session), "version", None)
    overall = monitor.accuracy(session, version, None, None, "all", None)
    fam = monitor.accuracy(session, version, None, None, "family", None)
    by_family = [] if fam.empty else [
        {"family": k, "points": [{"week": str(r.week), "bias": r.bias} for r in g.itertuples()]} for k, g in fam.groupby("scope_key")
    ]
    return {"model_version": version, "overall": [] if overall.empty else [{"week": str(r.week), "bias": r.bias} for r in overall.itertuples()],
            "by_family": by_family}


@router.post("/recompute", dependencies=[Depends(rate_limit("recompute", 5))])
def recompute(body: RecomputeRequest | None = None, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    n = monitor.recompute_metrics(session, body.weeks if body else None)
    raised = monitor.evaluate_alerts(session)
    return {"rows_written": n, "alerts_raised": raised}
