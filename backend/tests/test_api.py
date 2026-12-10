"""User API: forecasts, errors, idempotency, ingestion, dashboards."""

from __future__ import annotations

import pandas as pd
import pytest
from conftest import USER
from sqlalchemy import func, select


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/api/v1/ready")
    assert r.status_code == 200 and r.json()["model"]


def test_api_key_required(client):
    r = client.get("/api/v1/stores")
    assert r.status_code == 401
    assert set(r.json()["error"]) >= {"code", "message"}
    assert client.get("/api/v1/mlops/models", headers=USER).status_code == 403


def test_forecast_all_series_and_idempotent(client, db):
    from app.db import models as m

    r = client.post("/api/v1/forecast", json={}, headers=USER)
    assert r.status_code in (200, 201), r.text
    body = r.json()
    assert len(body["items"]) == 9
    assert all(i["prediction"] >= 0 for i in body["items"])
    assert all(i["naive_prediction"] is not None for i in body["items"])
    again = client.post("/api/v1/forecast", json={}, headers=USER)
    assert again.status_code == 200 and again.json()["run_id"] == body["run_id"]
    with db.new_session() as s:
        assert s.scalar(select(func.count()).select_from(m.ForecastRun)) == 1
        assert s.scalar(select(func.count()).select_from(m.FeatureSnapshot)) > 0
    csv = client.get(f"/api/v1/forecast/{body['run_id']}?format=csv", headers=USER)
    assert csv.status_code == 200 and csv.text.startswith("store_nbr,family")


def test_unknown_series_is_422(client):
    r = client.post("/api/v1/forecast", json={"series": [{"store_nbr": 999, "family": "DAIRY"}]}, headers=USER)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_series"


def test_incomplete_origin_week_is_409(client):
    latest = client.get("/api/v1/weeks/latest", headers=USER).json()
    future_origin = str((pd.Timestamp(latest["latest_complete_week"]) + pd.Timedelta(weeks=1)).date())
    r = client.post("/api/v1/forecast", json={"origin_week": future_origin}, headers=USER)
    assert r.status_code == 409 and r.json()["error"]["code"] == "incomplete_origin_week"


def test_origin_must_be_sunday(client):
    r = client.post("/api/v1/forecast", json={"origin_week": "2017-01-03"}, headers=USER)
    assert r.status_code == 422


def test_sales_upsert_and_validation(client, db):
    from app.db import models as m

    row = {"date": "2017-01-03", "store_nbr": 1, "family": "DAIRY", "sales": 123.0, "onpromotion": 1}
    assert client.post("/api/v1/sales", json={"rows": [row]}, headers=USER).status_code == 200
    assert client.post("/api/v1/sales", json={"rows": [{**row, "sales": 7.0}]}, headers=USER).status_code == 200
    with db.new_session() as s:
        got = s.get(m.SalesDaily, (1, "DAIRY", pd.Timestamp("2017-01-03").date()))
        assert got.sales == 7.0
    bad = client.post("/api/v1/sales", json={"rows": [{**row, "sales": -1}]}, headers=USER)
    assert bad.status_code == 422 and "error" in bad.json()


def test_series_and_history(client):
    series = client.get("/api/v1/series", headers=USER).json()
    assert len(series) == 9
    h = client.get("/api/v1/series/1/DAIRY/history", headers=USER).json()
    assert h["actuals"] and {"week", "sales"} <= set(h["actuals"][0])


@pytest.mark.parametrize("name", [
    "overview", "series-explorer?store_nbr=1&family=DAIRY", "movers", "seasonality?family=DAIRY",
    "holiday-promo-impact", "accuracy-for-users", "explain?store_nbr=1&family=DAIRY",
])
def test_dashboards(client, name):
    client.post("/api/v1/forecast", json={}, headers=USER)
    r = client.get(f"/api/v1/dashboards/{name}", headers=USER)
    assert r.status_code == 200, r.text
