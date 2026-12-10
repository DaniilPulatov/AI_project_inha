"""Feature and target drift vs the champion's training reference."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import monitor
from app.db.session import get_session
from app.deps import Caller, ml_engineer

router = APIRouter(prefix="/drift", tags=["mlops: drift"])


@router.get("/features")
def features(weeks: int = Query(8, ge=1, le=52), session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    """PSI and KS per feature: last `weeks` weeks of the feature store vs feature_reference.
    PSI above 0.2 = notable drift."""
    return monitor.feature_drift(session, weeks)


@router.get("/target")
def target(weeks: int = Query(8, ge=1, le=52), session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    """Recent actual sales level (log1p) vs the training distribution."""
    return monitor.target_drift(session, weeks)
