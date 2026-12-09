"""Migrations, seeding, feature store, the prediction_vs_actual view."""

from __future__ import annotations

import pandas as pd
from sqlalchemy import func, select, text


def test_migrations_up_down_up(db):
    from alembic import command
    from alembic.config import Config
    from conftest import ROOT

    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    with db.get_engine().begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")


def test_seed_counts_and_feature_store(seeded, db, synthetic_dir):
    from app.core import features as F
    from app.db import models as m

    with db.new_session() as s:
        n_series = s.scalar(select(func.count()).select_from(select(m.WeeklySales.store_nbr, m.WeeklySales.family).distinct().subquery()))
        assert n_series == 9
        assert s.scalar(select(func.count()).select_from(m.FeatureStore)) > 0
        assert s.scalar(select(func.count()).select_from(m.FeatureReference)) == len(F.feature_columns()) - 2 + 1
    # rebuild is idempotent
    from app.core import build_features

    before = seeded
    again = build_features.rebuild()
    assert again["weekly_rows"] == before["weekly_rows"] and again["feature_rows"] == before["feature_rows"]


def test_view_prediction_vs_actual(client, db):
    from conftest import USER

    raw = pd.read_csv(client.app.state.data_dir / "train.csv") if hasattr(client.app.state, "data_dir") else None
    del raw
    run = client.post("/api/v1/forecast", json={}, headers=USER).json()
    with db.get_engine().connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM prediction_vs_actual")).scalar() == 0  # no actuals yet
    # actuals for the target week arrive
    from conftest import ROOT  # noqa: F401
    target = pd.Timestamp(run["target_week"])
    days = pd.date_range(target - pd.Timedelta(days=6), target)
    rows = [{"date": str(d.date()), "store_nbr": i["store_nbr"], "family": i["family"], "sales": 10.0, "onpromotion": 0}
            for i in run["items"] for d in days]
    assert client.post("/api/v1/sales", json={"rows": rows}, headers=USER).status_code == 200
    with db.get_engine().connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM prediction_vs_actual")).scalar() == 9
