"""Automated lifecycle: which alerts trigger a retrain, and when a candidate is promoted."""

from __future__ import annotations

from datetime import timedelta


def test_degradation_alerts_only_open_model_alerts_after_newest_model(seeded, db):
    from app.core import jobs
    from app.db import models as m

    with db.new_session() as s:
        trained = s.query(m.ModelVersion).one().created_at
        s.add_all([
            m.Alert(kind="wape", severity="warning", payload={}, created_at=trained - timedelta(hours=1)),  # answered by that model
            m.Alert(kind="bias", severity="critical", payload={}, created_at=trained + timedelta(hours=1)),  # triggers
            m.Alert(kind="missing_series", severity="warning", payload={}, created_at=trained + timedelta(hours=1)),  # feed issue
            m.Alert(kind="rel_mase", severity="warning", payload={}, created_at=trained + timedelta(hours=1), acknowledged=True),
        ])
        s.commit()
        assert [a.kind for a in jobs.degradation_alerts(s)] == ["bias"]


def test_should_promote():
    from app.core.jobs import should_promote

    cmp = {"champion": {"wape": 0.17}, "naive": {"wape": 0.16}}
    assert should_promote(0.165, cmp)[0]  # beats the champion; naive is no bar
    assert not should_promote(0.18, cmp)[0]
    assert should_promote(0.10, {"naive": {"wape": 0.15}}) == (True, "no champion to beat")


def test_pipeline_runs_endpoint(client, db, monkeypatch):
    from app import config
    from app.api.v1.mlops import pipeline
    from app.db import models as m
    from conftest import ML

    assert client.get("/api/v1/mlops/pipeline/runs", headers=ML).json() == {"available": False, "runs": [], "next_run": None}

    monkeypatch.setenv("PREFECT_API_URL", "http://prefect.test/api")
    config.get_settings.cache_clear()
    run = {"id": "r1", "name": "calm-fox", "state_name": "Completed", "state_type": "COMPLETED", "start_time": "2026-12-09T19:26:00Z",
           "expected_start_time": "2026-12-09T19:26:00Z", "end_time": "2026-12-09T19:27:36Z", "total_run_time": 96.0,
           "parameters": {"scenario": "level_shift", "weeks": 4}}
    monkeypatch.setattr(pipeline, "prefect_runs", lambda limit: ([run, {**run, "id": "r2"}], None))
    with db.new_session() as s:
        s.add(m.Job(id="j1", kind="retrain", status="done", logs="", params={"flow_run_id": "r1"},
                    result={"version": "v2", "metrics": {"wape": 0.1477}, "comparison": {"champion": {"wape": 0.1527}},
                            "decision": "promoted", "decision_reason": "candidate WAPE 0.1477 < champion 0.1527"}))
        s.commit()
    body = client.get("/api/v1/mlops/pipeline/runs", headers=ML).json()
    assert body["available"] and [r["id"] for r in body["runs"]] == ["r1", "r2"]
    assert body["runs"][0]["retrain"]["decision"] == "promoted" and body["runs"][0]["retrain"]["champion_wape"] == 0.1527
    assert body["runs"][1]["retrain"] is None  # a run that did not retrain
