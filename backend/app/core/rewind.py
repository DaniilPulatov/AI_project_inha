"""Rewind the database to the seed cutoff, so the simulator can replay the held-out weeks again.

simulator/seed.py stores the cutoff (last loaded complete week) in app_config["seed_cutoff"].
Everything the simulator produced after it is deleted: sales and transactions, weekly
aggregates and features, forecast runs (with predictions and feature snapshots), weekly
metrics, simulated holidays, and all alerts. Raw history up to the cutoff, the model
registry, jobs and logs are kept.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import models as m
from app.db import repo

CUTOFF_KEY = "seed_cutoff"


def seed_cutoff(session: Session) -> date | None:
    value = repo.get_config(session, CUTOFF_KEY, {}).get("week")
    return date.fromisoformat(value) if value else None


def rewind(session: Session) -> dict:
    cut = seed_cutoff(session)
    if cut is None:
        raise LookupError("no seed cutoff stored; run `make seed` once")
    runs = select(m.ForecastRun.run_id).where(m.ForecastRun.target_week > cut)
    steps = [
        ("feature_snapshots", delete(m.FeatureSnapshot).where(m.FeatureSnapshot.run_id.in_(runs))),
        ("predictions", delete(m.Prediction).where(m.Prediction.run_id.in_(runs))),
        ("forecast_runs", delete(m.ForecastRun).where(m.ForecastRun.target_week > cut)),
        ("metrics_weekly", delete(m.MetricsWeekly).where(m.MetricsWeekly.week > cut)),
        ("alerts", delete(m.Alert)),
        ("sales_daily", delete(m.SalesDaily).where(m.SalesDaily.date > cut)),
        ("transactions", delete(m.Transaction).where(m.Transaction.date > cut)),
        ("weekly_sales", delete(m.WeeklySales).where(m.WeeklySales.week_end > cut)),
        ("feature_store", delete(m.FeatureStore).where(m.FeatureStore.week_end > cut)),
        # holiday_shock adds "Simulated ..." events; real holidays from the CSV are kept
        ("holidays", delete(m.Holiday).where(m.Holiday.date > cut, m.Holiday.description.like("Simulated%"))),
    ]
    deleted = {}
    for name, stmt in steps:
        deleted[name] = session.execute(stmt.execution_options(synchronize_session=False)).rowcount
    session.commit()
    return {"cutoff": str(cut), "deleted": deleted}
