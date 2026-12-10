"""Chart-ready JSON for the user dashboards (all default to the latest run).

Only aggregation and display logic lives here; numbers come from stored
predictions, weekly_sales and the model artifact (explain).
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import features as F
from app.core import metrics
from app.core.predictor import explain_rows, predictor
from app.db import models as m
from app.db import repo
from app.db.session import get_session
from app.deps import Caller, caller
from app.errors import ApiError

router = APIRouter(prefix="/dashboards", tags=["dashboards"])

# Plain-language names for the "why this forecast" view.
FEATURE_LABELS = {
    "sales_lag_1": "last week's sales", "sales_lag_2": "sales 2 weeks ago", "sales_lag_52": "same week last year",
    "sales_roll4_mean": "4-week average", "sales_roll13_mean": "13-week average", "sales_roll26_mean": "26-week average",
    "sales_roll52_mean": "52-week average", "onpromotion": "items on promotion", "has_holiday": "holiday this week",
    "is_holiday_days": "holiday days this week", "week_of_year": "season (week of year)", "month": "season (month)",
    "store_nbr": "store", "family": "product family", "series_age": "store age",
}


def _r(x, n=2):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), n)


def _run(session: Session, run_id: str | None) -> m.ForecastRun:
    if run_id:
        from app.api.v1.forecast import get_run

        return get_run(session, run_id)
    run = session.execute(select(m.ForecastRun).where(m.ForecastRun.status == "ok").order_by(m.ForecastRun.created_at.desc()).limit(1)).scalar()
    if run is None:
        raise ApiError(404, "no_runs", "no forecast has been made yet")
    return run


def _preds(session: Session, run: m.ForecastRun) -> pd.DataFrame:
    q = select(m.Prediction.store_nbr, m.Prediction.family, m.Prediction.prediction, m.Prediction.naive_prediction,
               m.Prediction.lower, m.Prediction.upper).where(m.Prediction.run_id == run.run_id)
    return pd.read_sql(q, session.connection())


def _weekly(session: Session, start, end) -> pd.DataFrame:
    return repo.load_weekly(session, start, end)


def _with_context(session: Session, run: m.ForecastRun) -> pd.DataFrame:
    """Predictions + last week's actual + same week last year + store info."""
    p = _preds(session, run)
    tw = pd.Timestamp(run.target_week)
    ly = tw - pd.Timedelta(weeks=52)
    wk = _weekly(session, ly.date(), run.origin_week)
    last = wk[wk["date"] == pd.Timestamp(run.origin_week)][F.KEY + ["sales"]].rename(columns={"sales": "last_week"})
    lyr = wk[wk["date"] == ly][F.KEY + ["sales"]].rename(columns={"sales": "last_year"})
    st = repo.load_stores(session)[["store_nbr", "type", "cluster", "city"]]
    return p.merge(last, on=F.KEY, how="left").merge(lyr, on=F.KEY, how="left").merge(st, on="store_nbr", how="left")


def _pct(new, old):
    return None if not old else _r(100 * (new - old) / old, 1)


@router.get("/overview")
def overview(run_id: str | None = None, session: Session = Depends(get_session), _: Caller = Depends(caller)):
    run = _run(session, run_id)
    d = _with_context(session, run)
    total, last, ly = d["prediction"].sum(), d["last_week"].sum(), d["last_year"].sum()
    fam = d.groupby("family")[["prediction", "last_week"]].sum()
    fam["change_pct"] = 100 * (fam["prediction"] - fam["last_week"]) / fam["last_week"].replace(0, np.nan)
    fam = fam.sort_values("prediction", ascending=False)
    by_type = d.groupby("type")["prediction"].sum().sort_index()
    by_cluster = d.groupby("cluster")["prediction"].sum().sort_index()
    movers = fam.dropna(subset=["change_pct"]).sort_values("change_pct")
    return {
        "run_id": str(run.run_id), "target_week": run.target_week, "model_version": run.model_version,
        "kpis": {
            "total_forecast": _r(total), "last_week": _r(last), "same_week_last_year": _r(ly),
            "change_vs_last_week_pct": _pct(total, last), "change_vs_last_year_pct": _pct(total, ly),
            "n_series": int(len(d)),
        },
        "top_rising": [{"family": f, "change_pct": _r(v, 1)} for f, v in movers["change_pct"].tail(5)[::-1].items() if v > 0],
        "top_falling": [{"family": f, "change_pct": _r(v, 1)} for f, v in movers["change_pct"].head(5).items() if v < 0],
        "by_family": {"x": fam.index.tolist(), "series": [
            {"name": "forecast", "y": [_r(v) for v in fam["prediction"]]},
            {"name": "last week", "y": [_r(v) for v in fam["last_week"]]},
        ]},
        "by_store_type": {"x": by_type.index.tolist(), "y": [_r(v) for v in by_type]},
        "by_cluster": {"x": [int(c) for c in by_cluster.index], "y": [_r(v) for v in by_cluster]},
    }


@router.get("/series-explorer")
def series_explorer(
    store_nbr: int, family: str, run_id: str | None = None, weeks: int = Query(52, ge=4, le=260),
    session: Session = Depends(get_session), _: Caller = Depends(caller),
):
    run = _run(session, run_id)
    tw = pd.Timestamp(run.target_week)
    start = tw - pd.Timedelta(weeks=weeks + 52)
    key = pd.DataFrame({"store_nbr": [store_nbr], "family": [family]})
    h = repo.load_weekly(session, start.date(), tw.date(), series=key)
    if h.empty:
        raise ApiError(404, "series_not_found", f"no history for store {store_nbr} / {family}")
    h = h.set_index("date")["sales"].asfreq("W", fill_value=0)
    roll4, roll12 = h.rolling(4, min_periods=1).mean(), h.rolling(12, min_periods=1).mean()
    shown = h[h.index > tw - pd.Timedelta(weeks=weeks + 1)]
    shown = shown[shown.index < tw]
    p = _preds(session, run)
    row = p[(p["store_nbr"] == store_nbr) & (p["family"] == family)]
    fc = None if row.empty else row.iloc[0]
    return {
        "store_nbr": store_nbr, "family": family, "target_week": run.target_week,
        "x": [d.date().isoformat() for d in shown.index] + [tw.date().isoformat()],
        "actual": [_r(v) for v in shown] + [None],
        "last_year": [_r(h.get(d - pd.Timedelta(weeks=52))) for d in shown.index] + [_r(h.get(tw - pd.Timedelta(weeks=52)))],
        "roll4_mean": [_r(roll4[d]) for d in shown.index] + [None],
        "roll12_mean": [_r(roll12[d]) for d in shown.index] + [None],
        "forecast": {"week": run.target_week, "value": None if fc is None else _r(fc["prediction"]),
                     "lower": None if fc is None else _r(fc["lower"]), "upper": None if fc is None else _r(fc["upper"])},
    }


@router.get("/movers")
def movers(run_id: str | None = None, n: int = Query(15, ge=1, le=100), session: Session = Depends(get_session), _: Caller = Depends(caller)):
    run = _run(session, run_id)
    d = _with_context(session, run)
    d["abs_change"] = d["prediction"] - d["last_week"]
    d["change_pct"] = 100 * d["abs_change"] / d["last_week"].replace(0, np.nan)
    series_info = {(r["store_nbr"], r["family"]): r for r in _series_flags(session, run)}
    # unusual: forecast far outside the series' own recent range
    d["unusual"] = (d["change_pct"].abs() > 50) & (d["last_week"] > 20)

    def rows(df):
        return [{
            "store_nbr": int(r.store_nbr), "family": r.family, "forecast": _r(r.prediction), "last_week": _r(r.last_week),
            "abs_change": _r(r.abs_change), "change_pct": _r(r.change_pct, 1), "unusual": bool(r.unusual),
            **series_info.get((r.store_nbr, r.family), {}),
        } for r in df.itertuples()]

    return {
        "run_id": str(run.run_id),
        "largest_abs_change": rows(d.reindex(d["abs_change"].abs().sort_values(ascending=False).index).head(n)),
        "largest_pct_change": rows(d.dropna(subset=["change_pct"]).query("last_week > 20")
                                   .pipe(lambda x: x.reindex(x["change_pct"].abs().sort_values(ascending=False).index)).head(n)),
        "unusual": rows(d[d["unusual"]].head(n)),
        "sparse_or_new": [s for s in series_info.values() if s["sparse"] or s["new"]][:n],
    }


def _series_flags(session: Session, run: m.ForecastRun) -> list[dict]:
    """sparse = more than half of the last 26 weeks without sales;
    new = first sale falls inside the last 26 weeks (short history)."""
    tw = pd.Timestamp(run.target_week)
    window_start = tw - pd.Timedelta(weeks=26)
    w = repo.load_weekly(session, window_start.date(), run.origin_week)
    if w.empty:
        return []
    zero = w.assign(z=w["sales"] == 0).groupby(F.KEY)["z"].mean()
    first_sale = w[w["sales"] > 0].groupby(F.KEY)["date"].min()
    ws = m.WeeklySales
    had_before = set(session.execute(
        select(ws.store_nbr, ws.family).where(ws.week_end < window_start.date(), ws.sales > 0).distinct()
    ).tuples())
    out = []
    for s, f in zero.index:
        new = (s, f) in first_sale.index and (s, f) not in had_before
        out.append({"store_nbr": int(s), "family": f, "sparse": bool(zero[(s, f)] > 0.5), "new": bool(new)})
    return out


@router.get("/seasonality")
def seasonality(
    family: str | None = None, store_nbr: int | None = None, session: Session = Depends(get_session), _: Caller = Depends(caller),
):
    q = select(m.WeeklySales.week_end, m.WeeklySales.sales).where(m.WeeklySales.is_complete.is_(True))
    if family:
        q = q.where(m.WeeklySales.family == family)
    if store_nbr:
        q = q.where(m.WeeklySales.store_nbr == store_nbr)
    w = pd.read_sql(q, session.connection())
    if w.empty:
        raise ApiError(404, "no_data", "no history for this selection")
    w["week_end"] = pd.to_datetime(w["week_end"])
    tot = w.groupby("week_end")["sales"].sum().reset_index()  # total of the selection per week
    tot["woy"] = tot["week_end"].dt.isocalendar().week.astype(int)
    tot["month"] = tot["week_end"].dt.month
    by_woy = tot.groupby("woy")["sales"].mean()
    by_month = tot.groupby("month")["sales"].mean()
    # upcoming holidays (next 8 weeks after the newest data)
    last = tot["week_end"].max()
    hol = repo.load_holidays(session)
    up = hol[(hol["date"] > last) & (hol["date"] <= last + timedelta(weeks=8)) & (hol["locale"] == "National")]
    return {
        "family": family, "store_nbr": store_nbr,
        "week_of_year": {"x": by_woy.index.tolist(), "y": [_r(v) for v in by_woy]},
        "month": {"x": by_month.index.tolist(), "y": [_r(v) for v in by_month]},
        "upcoming_holidays": [{"date": d.date(), "description": s, "type": t} for d, s, t in zip(up["date"], up["description"], up["type"])],
    }


@router.get("/holiday-promo-impact")
def holiday_promo_impact(weeks: int = Query(104, ge=8, le=520), session: Session = Depends(get_session), _: Caller = Depends(caller)):
    """Average uplift per family: holiday vs non-holiday weeks, promo vs non-promo weeks.
    Uplift is relative to each series' own 13-week average to remove level differences."""
    last = repo.latest_complete_week(session)
    if last is None:
        raise ApiError(404, "no_data", "no complete weeks yet")
    start = pd.Timestamp(last) - pd.Timedelta(weeks=weeks + 13)
    w = repo.load_weekly(session, start.date(), last)
    w = w[w["is_complete"]].sort_values(F.KEY + ["date"])
    w["base"] = w.groupby(F.KEY)["sales"].transform(lambda s: s.shift(1).rolling(13, min_periods=4).mean())
    w = w[(w["date"] > start + pd.Timedelta(weeks=13)) & (w["base"] > 0)]
    hol = F.prepare_holidays(w[F.KEY + ["date"]], repo.load_holidays(session), repo.load_stores(session))
    w = w.merge(hol[F.KEY + ["date", "has_holiday"]], on=F.KEY + ["date"])
    w["ratio"] = w["sales"] / w["base"]
    w["promo"] = w["onpromotion"] > 0
    rows = []
    for fam, g in w.groupby("family"):
        def up(mask, g=g):
            a, b = g.loc[mask, "ratio"].mean(), g.loc[~mask, "ratio"].mean()
            return None if not (np.isfinite(a) and np.isfinite(b) and b) else _r(100 * (a / b - 1), 1)
        rows.append({"family": fam, "holiday_uplift_pct": up(g["has_holiday"] == 1), "promo_uplift_pct": up(g["promo"])})
    return {"weeks": weeks, "families": rows}


@router.get("/accuracy-for-users")
def accuracy_for_users(weeks: int = Query(8, ge=1, le=52), session: Session = Depends(get_session), _: Caller = Depends(caller)):
    """Recent forecasts vs actuals in plain terms (only weeks whose actuals are complete)."""
    from app.core.monitor import prediction_vs_actual

    pva = prediction_vs_actual(session)
    if pva.empty:
        return {"weeks": [], "families": [], "message": "No finished weeks yet: accuracy appears once actual sales arrive."}
    pva = pva.sort_values("target_week").drop_duplicates(F.KEY + ["target_week"], keep="last")
    recent = sorted(pva["target_week"].unique())[-weeks:]
    pva = pva[pva["target_week"].isin(recent)]
    by_week = []
    for wk, g in pva.groupby("target_week"):
        e = metrics.wape(g["sales"], g["prediction"])
        en = metrics.wape(g["sales"], g["naive_prediction"].fillna(0))
        by_week.append({"week": pd.Timestamp(wk).date(), "forecast_total": _r(g["prediction"].sum()), "actual_total": _r(g["sales"].sum()),
                        "error_pct": _r(100 * e, 1), "last_week_rule_error_pct": _r(100 * en, 1), "better_than_last_week": bool(e < en)})
    fam = []
    for f, g in pva.groupby("family"):
        e, en = metrics.wape(g["sales"], g["prediction"]), metrics.wape(g["sales"], g["naive_prediction"].fillna(0))
        fam.append({"family": f, "error_pct": _r(100 * e, 1), "last_week_rule_error_pct": _r(100 * en, 1), "better_than_last_week": bool(e < en)})
    fam.sort(key=lambda r: (r["error_pct"] is None, r["error_pct"]))
    return {"weeks": by_week, "families": fam}


@router.get("/explain")
def explain(
    store_nbr: int, family: str, run_id: str | None = None, top: int = Query(8, ge=1, le=30),
    session: Session = Depends(get_session), _: Caller = Depends(caller),
):
    """Top drivers of one forecast (LightGBM pred_contrib on the log scale)."""
    run = _run(session, run_id)
    row = session.execute(select(m.FeatureStore.features).where(
        m.FeatureStore.store_nbr == store_nbr, m.FeatureStore.family == family,
        m.FeatureStore.week_end == run.target_week, m.FeatureStore.feature_version == F.FEATURE_VERSION,
    )).scalar()
    if row is None:
        raise ApiError(404, "no_features", "no stored features for this series and week")
    artifact = predictor.artifact(session, run.model_version)
    df = pd.DataFrame([{**row, "store_nbr": store_nbr, "family": family}])
    df = F.set_categories(df.astype({c: float for c in row}), artifact["categories"])
    ex = explain_rows(artifact, df, top=top)[0]
    for d in ex["drivers"]:
        d["label"] = FEATURE_LABELS.get(d["feature"], d["feature"].replace("_", " "))
        d["effect_pct"] = _r(100 * (np.exp(d["contribution"]) - 1), 1)  # multiplicative effect on sales
    return {"run_id": str(run.run_id), "target_week": run.target_week, **ex}
