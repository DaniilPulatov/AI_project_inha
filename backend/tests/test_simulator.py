"""Simulator: clean replay, faults really applied, runs continue, reset rewinds to the seed cutoff."""

from __future__ import annotations

from conftest import ML
from sqlalchemy import func, select


def _api(client):
    from simulator.simulate import Api

    api = Api.__new__(Api)  # skip __post_init__: talk to the in-process app instead of HTTP
    api.base, api.key = "", ML["X-API-Key"]
    client.base_url = str(client.base_url).rstrip("/") + "/api/v1"
    client.headers.update(ML)
    api.client = client
    return api


def _run(api, data_dir, scenario, weeks):
    from simulator.simulate import load_scenario, simulate

    return simulate(api, data_dir, load_scenario(scenario, {}), weeks, speed=0, seed=1)


def test_normal_then_continue_then_reset(client, db, synthetic_dir, seeded):
    from app.db import models as m

    api = _api(client)
    cutoff = api.get("/weeks/latest")["latest_complete_week"]

    first = _run(api, synthetic_dir, "normal", 2)
    assert first["weeks_simulated"] == 2
    assert first["mean_wape"] is not None  # metrics of each week are read after they are written
    after_first = api.get("/weeks/latest")["latest_complete_week"]
    assert after_first > cutoff

    second = _run(api, synthetic_dir, "normal", 1)  # continues, does not replay the same weeks
    assert second["first_week"] > after_first
    weeks = [r["week"] for r in api.get("/mlops/metrics/accuracy", scope="all")["rows"]]
    assert len(weeks) == 3

    r = client.post("/mlops/simulator/reset")
    assert r.status_code == 200, r.text
    assert r.json()["cutoff"] == cutoff
    assert api.get("/weeks/latest")["latest_complete_week"] == cutoff
    assert api.get("/mlops/metrics/accuracy", scope="all")["rows"] == []
    with db.new_session() as s:
        assert s.execute(select(func.count()).select_from(m.Alert)).scalar() == 0
        assert s.execute(select(func.max(m.ForecastRun.target_week))).scalar() is None

    again = _run(api, synthetic_dir, "normal", 1)  # the same weeks can be replayed after a reset
    assert again["first_week"] == first["first_week"]


def test_level_shift_changes_stored_actuals(client, db, synthetic_dir, seeded):
    import pandas as pd
    from app.db import models as m

    api = _api(client)
    summary = _run(api, synthetic_dir, "level_shift", 1)  # start_week 3 in scenarios.yaml: week 0 is still clean
    week0 = pd.Timestamp(summary["first_week"])
    truth = pd.read_csv(synthetic_dir / "train.csv", parse_dates=["date"])
    truth = truth[(truth["date"] > week0 - pd.Timedelta(days=7)) & (truth["date"] <= week0)]["sales"].sum()
    with db.new_session() as s:
        stored = s.execute(select(func.sum(m.SalesDaily.sales)).where(m.SalesDaily.date > (week0 - pd.Timedelta(days=7)).date())).scalar()
    assert stored == truth

    client.post("/mlops/simulator/reset")
    from simulator.simulate import load_scenario, simulate

    sc = load_scenario("level_shift", {"start_week": 0})
    summary = simulate(api, synthetic_dir, sc, 1, speed=0, seed=1)
    with db.new_session() as s:
        stored = s.execute(select(func.sum(m.SalesDaily.sales)).where(m.SalesDaily.date > (week0 - pd.Timedelta(days=7)).date())).scalar()
    assert abs(stored - truth * sc["factor"]) < 1e-6 * max(truth, 1)
