"""Bulk ingestion (used by the simulator and real data feeds).

Every endpoint validates the payload with Pydantic, upserts (ON CONFLICT),
writes an ingest_log row and emits the after_ingest hook.
"""

from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import features as F
from app.core import hooks
from app.db import models as m
from app.db import repo
from app.db.session import get_session
from app.deps import Caller, caller
from app.schemas.api import HolidaysIn, IngestOut, OilIn, SalesIn

router = APIRouter(tags=["data"])


def _log(session: Session, kind: str, df: pd.DataFrame, dup: int, late: int = 0) -> None:
    session.add(m.IngestLog(
        kind=kind, n_rows=len(df), n_duplicates=dup, late_rows=late,
        min_date=df["date"].min() if len(df) else None, max_date=df["date"].max() if len(df) else None,
    ))


@router.post("/sales", response_model=IngestOut)
def ingest_sales(body: SalesIn, tasks: BackgroundTasks, session: Session = Depends(get_session), _: Caller = Depends(caller)):
    df = pd.DataFrame([r.model_dump() for r in body.rows], columns=["date", "store_nbr", "family", "sales", "onpromotion"])
    dup = int(df.duplicated(["store_nbr", "family", "date"]).sum())
    df = df.drop_duplicates(["store_nbr", "family", "date"], keep="last")
    newest = session.execute(select(func.max(m.WeeklySales.week_end))).scalar()
    weeks = sorted(set(F.week_end(pd.to_datetime(df["date"])).dt.date)) if len(df) else []
    late = int((F.week_end(pd.to_datetime(df["date"])).dt.date < newest).sum()) if newest and len(df) else 0

    repo.upsert(session, m.SalesDaily, repo.df_records(df), ["store_nbr", "family", "date"])
    repo.refresh_weekly_sales(session, weeks)
    _log(session, "sales", df, dup, late)
    session.commit()
    tasks.add_task(hooks.emit, "after_ingest", {"kind": "sales", "weeks": [str(w) for w in weeks], "n_rows": len(df)})
    return IngestOut(kind="sales", n_rows=len(df), n_duplicates=dup, late_rows=late, weeks_refreshed=weeks)


@router.post("/holidays", response_model=IngestOut)
def ingest_holidays(body: HolidaysIn, tasks: BackgroundTasks, session: Session = Depends(get_session), _: Caller = Depends(caller)):
    df = pd.DataFrame([r.model_dump() for r in body.rows])
    natural = ["date", "type", "locale", "locale_name", "description"]
    dup = int(df.duplicated(natural).sum()) if len(df) else 0
    df = df.drop_duplicates(natural, keep="last") if len(df) else df
    repo.upsert(session, m.Holiday, repo.df_records(df), natural)
    _log(session, "holidays", df if len(df) else pd.DataFrame({"date": []}), dup)
    session.commit()
    tasks.add_task(hooks.emit, "after_ingest", {"kind": "holidays", "n_rows": len(df)})
    return IngestOut(kind="holidays", n_rows=len(df), n_duplicates=dup)


@router.post("/oil", response_model=IngestOut)
def ingest_oil(body: OilIn, tasks: BackgroundTasks, session: Session = Depends(get_session), _: Caller = Depends(caller)):
    df = pd.DataFrame([r.model_dump() for r in body.rows], columns=["date", "price"])
    dup = int(df.duplicated("date").sum())
    df = df.drop_duplicates("date", keep="last")
    repo.upsert(session, m.OilPrice, repo.df_records(df), ["date"])
    _log(session, "oil", df, dup)
    session.commit()
    tasks.add_task(hooks.emit, "after_ingest", {"kind": "oil", "n_rows": len(df)})
    return IngestOut(kind="oil", n_rows=len(df), n_duplicates=dup)
