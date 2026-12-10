"""Series metadata and history for dropdowns and charts."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import models as m
from app.db import repo
from app.db.session import get_session
from app.deps import Caller, caller
from app.errors import ApiError

router = APIRouter(tags=["series"])


@router.get("/stores")
def stores(session: Session = Depends(get_session), _: Caller = Depends(caller)):
    rows = session.execute(select(m.Store).order_by(m.Store.store_nbr)).scalars()
    return [{"store_nbr": s.store_nbr, "city": s.city, "state": s.state, "type": s.type, "cluster": s.cluster} for s in rows]


@router.get("/families")
def families(session: Session = Depends(get_session), _: Caller = Depends(caller)):
    return sorted(session.execute(select(m.WeeklySales.family).distinct()).scalars())


@router.get("/weeks/latest")
def latest_weeks(session: Session = Depends(get_session), _: Caller = Depends(caller)):
    """Newest week end in weekly_sales and the newest complete one (default forecast origin)."""
    return {"latest_week": repo.latest_week(session), "latest_complete_week": repo.latest_complete_week(session)}


@router.get("/series")
def series(session: Session = Depends(get_session), _: Caller = Depends(caller)):
    """Every series with first/last week, mean weekly sales and a sparsity flag
    (more than half of the weeks without sales)."""
    w = m.WeeklySales
    q = (
        select(
            w.store_nbr, w.family, func.min(w.week_end), func.max(w.week_end), func.avg(w.sales),
            func.avg(cast(case((w.sales == 0, 1), else_=0), Integer)),
        )
        .group_by(w.store_nbr, w.family)
        .order_by(w.store_nbr, w.family)
    )
    store_info = {s.store_nbr: s for s in session.execute(select(m.Store)).scalars()}
    out = []
    for s, f, first, last, avg, zero_share in session.execute(q):
        st = store_info.get(s)
        out.append({
            "store_nbr": s, "family": f, "first_week": first, "last_week": last,
            "avg_weekly_sales": round(float(avg or 0), 2), "zero_share": round(float(zero_share or 0), 3),
            "sparse": bool((zero_share or 0) > 0.5),
            "city": st.city if st else None, "store_type": st.type if st else None, "cluster": st.cluster if st else None,
        })
    return out


@router.get("/series/{store_nbr}/{family}/history")
def history(
    store_nbr: int, family: str, start: date | None = None, end: date | None = None, with_forecasts: bool = True,
    session: Session = Depends(get_session), _: Caller = Depends(caller),
):
    w = m.WeeklySales
    q = select(w.week_end, w.sales, w.onpromotion, w.is_complete).where(w.store_nbr == store_nbr, w.family == family)
    if start:
        q = q.where(w.week_end >= start)
    if end:
        q = q.where(w.week_end <= end)
    rows = session.execute(q.order_by(w.week_end)).all()
    if not rows:
        raise ApiError(404, "series_not_found", f"no history for store {store_nbr} / {family}")
    out = {
        "store_nbr": store_nbr, "family": family,
        "actuals": [{"week": d, "sales": round(s, 2), "onpromotion": p, "complete": c} for d, s, p, c in rows],
        "forecasts": [],
    }
    if with_forecasts:
        p, r = m.Prediction, m.ForecastRun
        fq = (
            select(p.target_week, p.prediction, p.lower, p.upper, r.model_version, r.created_at)
            .join(r, r.run_id == p.run_id)
            .where(p.store_nbr == store_nbr, p.family == family)
            .order_by(p.target_week, r.created_at)
        )
        latest: dict = {}
        for t, pred, lo, hi, v, _c in session.execute(fq):
            latest[t] = {"week": t, "prediction": round(pred, 2), "lower": lo, "upper": hi, "model_version": v}
        out["forecasts"] = list(latest.values())
    return out
