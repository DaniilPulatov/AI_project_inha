"""DB-backed monitoring jobs: accuracy once actuals arrive, drift, data quality, alerts.

The formulas live in core/metrics.py and core/drift.py (pure); this module only
reads facts from the DB, calls them and writes results (metrics_weekly, alerts).
"""

from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import DEFAULT_THRESHOLDS
from app.core import drift, metrics, registry
from app.core import features as F
from app.core.predictor import predictor
from app.db import models as m
from app.db import repo

log = logging.getLogger(__name__)
THRESHOLDS_KEY = "thresholds"


def thresholds(session: Session) -> dict:
    return repo.get_config(session, THRESHOLDS_KEY, DEFAULT_THRESHOLDS)


# --------------------------------------------------------------------------- accuracy
def prediction_vs_actual(session: Session, weeks: list[date] | None = None) -> pd.DataFrame:
    """Rows of the prediction_vs_actual view (complete weeks only). When a series was
    forecast several times for the same week by the same model, the latest run counts."""
    sql = (
        "SELECT v.run_id, v.model_version, v.store_nbr, v.family, v.target_week, v.prediction, "
        "v.naive_prediction, v.actual, r.created_at FROM prediction_vs_actual v "
        "JOIN forecast_runs r ON r.run_id = v.run_id"
    )
    df = pd.read_sql(text(sql), session.connection())
    if df.empty:
        return df
    df["target_week"] = pd.to_datetime(df["target_week"]).dt.date
    if weeks is not None:
        df = df[df["target_week"].isin(set(weeks))]
    df = df.sort_values("created_at").drop_duplicates(["model_version", "store_nbr", "family", "target_week"], keep="last")
    return df.rename(columns={"actual": "sales"})


def _scale_for(session: Session, version: str) -> pd.DataFrame | None:
    try:
        return predictor.artifact(session, version).get("mase_scale")
    except Exception:  # noqa: BLE001 - artifact file missing: metrics without MASE
        log.warning("no artifact for %s; MASE skipped", version)
        return None


def recompute_metrics(session: Session, weeks: list[date] | None = None) -> int:
    """(Re)compute metrics_weekly for weeks whose actuals are complete. Idempotent."""
    pva = prediction_vs_actual(session, weeks)
    if pva.empty:
        return 0
    rows = []
    for version, by_version in pva.groupby("model_version"):
        scale = _scale_for(session, version)
        for week, wk in by_version.groupby("target_week"):
            scopes = [("all", "all", wk)]
            scopes += [("store", str(k), g) for k, g in wk.groupby("store_nbr")]
            scopes += [("family", str(k), g) for k, g in wk.groupby("family")]
            for scope, key, g in scopes:
                ev = metrics.evaluate(g, scale)
                rows.append({
                    "model_version": version, "week": week, "scope": scope, "scope_key": key,
                    "wape": _finite(ev["wape"]), "mase": _finite(ev.get("mase")), "rel_mase": _finite(ev["rel_mase"]),
                    "rmsle": _finite(ev["rmsle"]), "bias": _finite(ev["bias"]), "naive_wape": _finite(ev["naive_wape"]),
                    "n_series": ev["n_series"], "computed_at": m.utcnow(),
                })
    repo.upsert(session, m.MetricsWeekly, rows, ["model_version", "week", "scope", "scope_key"])
    session.commit()
    return len(rows)


def _finite(v) -> float | None:
    return None if v is None or not np.isfinite(v) else float(v)


def accuracy(session: Session, model_version: str | None, start: date | None, end: date | None, scope: str, key: str | None) -> pd.DataFrame:
    q = select(m.MetricsWeekly).where(m.MetricsWeekly.scope == scope)
    if model_version:
        q = q.where(m.MetricsWeekly.model_version == model_version)
    if start:
        q = q.where(m.MetricsWeekly.week >= start)
    if end:
        q = q.where(m.MetricsWeekly.week <= end)
    if key:
        q = q.where(m.MetricsWeekly.scope_key == key)
    df = pd.read_sql(q.order_by(m.MetricsWeekly.week), session.connection())
    return df.drop(columns=["computed_at"], errors="ignore")


# --------------------------------------------------------------------------- drift
def _reference(session: Session, version: str) -> dict[str, m.FeatureReference]:
    rows = session.execute(select(m.FeatureReference).where(m.FeatureReference.model_version == version)).scalars()
    return {r.feature_name: r for r in rows}


def recent_features(session: Session, weeks: int) -> pd.DataFrame:
    """Feature-store rows of the last `weeks` weeks (written by every forecast run)."""
    last = session.execute(select(func.max(m.FeatureStore.week_end)).where(m.FeatureStore.feature_version == F.FEATURE_VERSION)).scalar()
    if last is None:
        return pd.DataFrame()
    start = pd.Timestamp(last) - pd.Timedelta(weeks=weeks - 1)
    rows = session.execute(
        select(m.FeatureStore.features).where(m.FeatureStore.feature_version == F.FEATURE_VERSION, m.FeatureStore.week_end >= start.date())
    ).scalars().all()
    return pd.DataFrame(list(rows)).astype(float)


def feature_drift(session: Session, weeks: int = 8) -> dict:
    champ = registry.champion(session)
    if champ is None:
        return {"model_version": None, "features": []}
    ref = _reference(session, champ.version)
    cur = recent_features(session, weeks)
    importance = _importance(session, champ.version)
    out = []
    for name, r in ref.items():
        if name == "target_log" or name not in cur.columns:
            continue
        v = cur[name].to_numpy(dtype=float)
        out.append({
            "feature": name,
            "psi": _finite(drift.psi_from_quantiles(r.quantiles, v)),
            "ks": _finite(drift.ks_from_quantiles(r.quantiles, v)),
            "ref_mean": r.mean, "cur_mean": _finite(np.nanmean(v)) if np.isfinite(v).any() else None,
            "ref_nan_share": r.nan_share, "cur_nan_share": float(np.isnan(v).mean()),
            "importance": importance.get(name, 0.0),
        })
    out.sort(key=lambda d: -(d["psi"] or 0))
    return {"model_version": champ.version, "weeks": weeks, "n_rows": int(len(cur)), "features": out}


def _importance(session: Session, version: str) -> dict[str, float]:
    try:
        a = predictor.artifact(session, version)
        gain = a["model"].booster_.feature_importance("gain")
        gain = gain / gain.sum() if gain.sum() else gain
        return {f: round(float(g), 6) for f, g in zip(a["feature_list"], gain)}
    except Exception:  # noqa: BLE001
        return {}


def target_drift(session: Session, weeks: int = 8) -> dict:
    champ = registry.champion(session)
    if champ is None:
        return {"model_version": None}
    ref = _reference(session, champ.version).get("target_log")
    last = repo.latest_week(session)
    if ref is None or last is None:
        return {"model_version": champ.version, "available": False}
    start = pd.Timestamp(last) - pd.Timedelta(weeks=weeks - 1)
    wk = repo.load_weekly(session, start.date(), last)
    wk = wk[wk["is_complete"]]
    y = np.log1p(wk["sales"].to_numpy(dtype=float))
    q = np.asarray(ref.quantiles)
    by_week = wk.groupby("date")["sales"].sum()
    return {
        "model_version": champ.version, "weeks": weeks, "available": True,
        "train_max_log": float(q[-1]), "recent_max_log": float(y.max()) if y.size else None,
        "share_above_train_max": float((y > q[-1]).mean()) if y.size else None,
        "train_quantiles": {"p50": float(q[50]), "p90": float(q[90]), "p99": float(q[99])},
        "recent_quantiles": {k: float(np.quantile(y, p)) for k, p in (("p50", 0.5), ("p90", 0.9), ("p99", 0.99))} if y.size else {},
        "psi": _finite(drift.psi_from_quantiles(ref.quantiles, y)),
        "weekly_total": [{"week": str(d.date()), "sales": round(float(s), 1)} for d, s in by_week.items()],
        "unseen_series": _unseen_series(session, champ.categories),
    }


def _unseen_series(session: Session, categories: dict) -> list[dict]:
    """Series in the data whose store or family the champion never saw (cannot be forecast)."""
    known_store, known_fam = set(categories.get("store_nbr", [])), set(categories.get("family", []))
    s = repo.all_series(session)
    bad = s[~s["store_nbr"].isin(known_store) | ~s["family"].isin(known_fam)]
    return [{"store_nbr": int(r.store_nbr), "family": r.family} for r in bad.itertuples()]


# --------------------------------------------------------------------------- data quality
def data_quality(session: Session, weeks: int = 8) -> dict:
    last = repo.latest_week(session)
    if last is None:
        return {"available": False}
    start = pd.Timestamp(last) - pd.Timedelta(weeks=weeks - 1)
    wk = repo.load_weekly(session, start.date(), last)
    expected_series = len(repo.all_series(session))
    per_week = wk.groupby("date").agg(n_rows=("n_days", "size"), incomplete=("is_complete", lambda s: int((~s).sum())), empty=("n_days", lambda s: int((s == 0).sum())))
    per_week["missing_series"] = expected_series - per_week["n_rows"] + per_week["empty"]
    latest_run = session.execute(select(m.ForecastRun).order_by(m.ForecastRun.created_at.desc()).limit(1)).scalar()
    nan_rows = []
    if latest_run is not None:
        ref = _reference(session, latest_run.model_version)
        snaps = session.execute(select(m.FeatureSnapshot).where(m.FeatureSnapshot.run_id == latest_run.run_id)).scalars()
        nan_rows = [
            {"feature": s.feature_name, "nan_share": s.nan_share, "train_nan_share": ref[s.feature_name].nan_share if s.feature_name in ref else None}
            for s in snaps
        ]
        nan_rows.sort(key=lambda d: -(d["nan_share"] - (d["train_nan_share"] or 0)))
    ingests = session.execute(select(m.IngestLog).order_by(m.IngestLog.id.desc()).limit(50)).scalars().all()
    return {
        "available": True,
        "latest_week": str(last),
        "expected_series": expected_series,
        "weeks": [
            {"week": str(d.date()), "rows": int(r.n_rows), "incomplete_series": int(r.incomplete), "missing_series": int(r.missing_series)}
            for d, r in per_week.iterrows()
        ],
        "nan_shares": nan_rows,
        "duplicates_last_50_ingests": int(sum(i.n_duplicates for i in ingests)),
        "late_rows_last_50_ingests": int(sum(i.late_rows for i in ingests)),
        "ingestion_log": [
            {"id": i.id, "ts": i.ts.isoformat(), "kind": i.kind, "n_rows": i.n_rows, "n_duplicates": i.n_duplicates,
             "late_rows": i.late_rows, "min_date": str(i.min_date), "max_date": str(i.max_date)}
            for i in ingests
        ],
    }


# --------------------------------------------------------------------------- alerts
def _raise(session: Session, kind: str, severity: str, key: str, payload: dict) -> bool:
    """Create an alert unless an unacknowledged one with the same kind+key exists."""
    open_alerts = session.execute(select(m.Alert).where(m.Alert.kind == kind, m.Alert.acknowledged.is_(False))).scalars()
    if any(a.payload.get("key") == key for a in open_alerts):
        return False
    session.add(m.Alert(kind=kind, severity=severity, payload={"key": key, **payload}))
    return True


def _streak(values: list[float | None], bad) -> int:
    """Number of consecutive bad values at the end of the list."""
    n = 0
    for v in reversed(values):
        if v is None or not bad(v):
            break
        n += 1
    return n


def evaluate_alerts(session: Session) -> list[str]:
    """Built-in alert rules (section 7 thresholds). Returns the kinds raised."""
    th = thresholds(session)
    champ = registry.champion(session)
    raised: list[str] = []
    if champ is None:
        return raised
    need = int(th["consecutive_weeks"])
    acc = accuracy(session, champ.version, None, None, "all", "all")
    if len(acc):
        last_week = str(acc["week"].iloc[-1])
        val_wape = (champ.val_metrics or {}).get("wape")
        if val_wape:
            roll = acc["wape"].rolling(4, min_periods=1).mean().tolist()
            n = _streak(roll, lambda v: v > th["wape_ratio"] * val_wape)
            if n >= need and _raise(session, "wape", "warning", last_week, {"rolling4_wape": roll[-1], "val_wape": val_wape, "weeks": n}):
                raised.append("wape")
        n = _streak(acc["rel_mase"].tolist(), lambda v: v > th["rel_mase"])
        if n >= need and _raise(session, "rel_mase", "warning", last_week, {"rel_mase": acc["rel_mase"].iloc[-1], "weeks": n}):
            raised.append("rel_mase")
        n = _streak(acc["bias"].tolist(), lambda v: abs(v) > th["bias"])
        if n >= need and _raise(session, "bias", "critical", last_week, {"bias": acc["bias"].iloc[-1], "weeks": n}):
            raised.append("bias")

    fd = feature_drift(session)
    important = [f for f in fd["features"] if f["importance"] >= 0.02 and (f["psi"] or 0) > th["psi"]]
    if important:
        key = ",".join(sorted(f["feature"] for f in important))
        if _raise(session, "feature_drift", "warning", key, {"features": [{"feature": f["feature"], "psi": f["psi"]} for f in important]}):
            raised.append("feature_drift")

    td = target_drift(session)
    if td.get("available") and (td.get("share_above_train_max") or 0) > 0:
        if _raise(session, "target_level", "warning", str(repo.latest_week(session)), {"recent_max_log": td["recent_max_log"], "train_max_log": td["train_max_log"]}):
            raised.append("target_level")

    dq = data_quality(session, weeks=1)
    if dq.get("available") and dq["weeks"]:
        w = dq["weeks"][-1]
        if w["missing_series"] > 0 and _raise(session, "missing_series", "warning", w["week"], w):
            raised.append("missing_series")
        if w["incomplete_series"] > 0.1 * dq["expected_series"] and _raise(session, "incomplete_week", "info", w["week"], w):
            raised.append("incomplete_week")
        jumps = [r for r in dq["nan_shares"] if r["train_nan_share"] is not None and r["nan_share"] - r["train_nan_share"] > th["nan_share_jump"]]
        if jumps and _raise(session, "nan_share", "warning", ",".join(sorted(r["feature"] for r in jumps)), {"features": jumps}):
            raised.append("nan_share")
    session.commit()
    if raised:
        log.warning("alerts raised", extra={"alerts": raised})
    return raised


def on_after_ingest(payload: dict) -> None:
    """Hook listener: new actuals -> metrics -> alert rules (own DB session)."""
    from app.db.session import new_session

    if payload.get("kind") != "sales":
        return
    from app.core.build_features import refresh_weeks

    with new_session() as s:
        weeks = [date.fromisoformat(w) for w in payload.get("weeks", [])]
        refresh_weeks(s, weeks)  # keep the feature store (drift input) current
        s.commit()
        recompute_metrics(s, weeks or None)
        evaluate_alerts(s)
