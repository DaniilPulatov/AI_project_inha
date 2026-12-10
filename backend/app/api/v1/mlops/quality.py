"""Data quality: missing / incomplete weeks, NaN shares, duplicates, late data."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import monitor
from app.db.session import get_session
from app.deps import Caller, ml_engineer

router = APIRouter(prefix="/quality", tags=["mlops: quality"])


@router.get("/data")
def data(weeks: int = Query(8, ge=1, le=52), session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    return monitor.data_quality(session, weeks)
