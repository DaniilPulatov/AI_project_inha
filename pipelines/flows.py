"""Prefect pipeline: next week's data -> monitoring -> retrain on degradation -> compare -> promote.

Each run:
  1. ingest: replay the next held-back week(s) through the API, as a real data feed would
     (forecast first, then actuals; the API's after_ingest hook updates metrics, drift and alerts),
  2. check: open degradation alerts that no retrain has answered yet,
  3. retrain: if there are any (or force_retrain), train a candidate and compare it with the champion,
  4. promote: if the candidate wins (jobs.should_promote), make it the champion.
Every training run is logged to MLflow; the decision is added to that run.

    python -m pipelines.flows     # serve: daily schedule + manual runs from the Prefect UI
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core import jobs, registry  # noqa: E402
from app.db import models as m  # noqa: E402
from app.db.session import new_session  # noqa: E402
from prefect import (  # noqa: E402
    flow,
    get_run_logger,
    runtime,  # noqa: E402
    task,
)
from prefect.artifacts import create_markdown_artifact  # noqa: E402


@task
def ingest(scenario: str, weeks: int, start_week: int | None) -> dict:
    from simulator.simulate import Api, load_scenario, simulate

    api = Api(os.environ.get("API_URL", "http://localhost:8000"), os.environ.get("SIM_API_KEY", "dev-ml-key"))
    return simulate(api, ROOT / "data", load_scenario(scenario, {"start_week": start_week}), weeks, speed=0, seed=42)


@task
def check() -> list[dict]:
    # shortcut: the API's after_ingest hook evaluates alerts just after the metrics ingest waited for (<1 s seen);
    # sleep instead of a completion signal. Upgrade: have the hook record completion (e.g. in ingest_log) and poll it.
    time.sleep(5)
    with new_session() as s:
        return [{"id": a.id, "kind": a.kind, "severity": a.severity} for a in jobs.degradation_alerts(s)]


@task
def retrain(weeks_val: int) -> dict:
    # flow_run_id links the job to this Prefect run (ML Console -> Pipeline page)
    job_id = jobs.create("retrain", {"weeks_val": weeks_val, "trigger": "pipeline", "flow_run_id": str(runtime.flow_run.id)})
    jobs.run_retrain(job_id, {"weeks_val": weeks_val})  # same job the ML Console starts: shows up on its Retrain page
    with new_session() as s:
        job = s.get(m.Job, job_id)
        if job.status != "done":
            raise RuntimeError(f"retrain job {job_id} {job.status}:\n{job.logs[-3000:]}")
        return {"job_id": job_id, **job.result}


@task
def promote(version: str, alert_ids: list[int]) -> None:
    with new_session() as s:
        registry.promote(s, version, by="pipeline")
        for a in s.query(m.Alert).filter(m.Alert.id.in_(alert_ids)):
            a.acknowledged = True  # answered by the new champion
        s.commit()


def record_decision(result: dict, promoted: bool, reason: str) -> None:
    """On the retrain job (ML Console -> Pipeline) and on its MLflow run."""
    with new_session() as s:
        job = s.get(m.Job, result["job_id"])
        job.result = {**job.result, "decision": "promoted" if promoted else "rejected", "decision_reason": reason}
        s.commit()
    if not (os.environ.get("MLFLOW_TRACKING_URI") and result.get("mlflow_run_id")):
        return
    from mlflow import MlflowClient

    client, run_id = MlflowClient(), result["mlflow_run_id"]
    client.set_tag(run_id, "decision", "promoted" if promoted else "rejected")
    client.set_tag(run_id, "decision_reason", reason)
    if promoted:
        client.set_tag(run_id, "status", "champion")
    champ = (result.get("comparison") or {}).get("champion")
    if champ:
        client.log_metric(run_id, "champion_wape_same_weeks", float(champ["wape"]))


@flow(name="demand-pipeline")
def demand_pipeline(scenario: str = "normal", weeks: int = 1, start_week: int | None = None,
                    force_retrain: bool = False, weeks_val: int = 2) -> dict:
    """scenario/weeks/start_week: what to replay (see simulator/scenarios.yaml; faults start at
    start_week counted inside this run). weeks=0 only checks alerts.
    weeks_val: the candidate is judged on the last weeks_val weeks, trained on everything before.
    Keep it small: after a change in demand it must have seen some changed weeks to be judged fairly."""
    log = get_run_logger()
    report: dict = {"ingest": ingest(scenario, weeks, start_week)}
    alerts = check()
    report.update(alerts=alerts, retrained=False, promoted=False)
    log.info("ingest: %s; open degradation alerts: %s", report["ingest"], [a["kind"] for a in alerts])

    if alerts or force_retrain:
        result = retrain(weeks_val)
        comparison = result.get("comparison")
        if comparison:
            ok, reason = jobs.should_promote(result["metrics"]["wape"], comparison)
        else:
            ok, reason = False, f"comparison failed: {result.get('comparison_error')}"
        if ok:
            promote(result["version"], [a["id"] for a in alerts])
        record_decision(result, ok, reason)
        report.update(retrained=True, candidate=result["version"], promoted=ok, reason=reason)
        log.info("candidate %s: %s (%s)", result["version"], "PROMOTED" if ok else "rejected", reason)

    ing = report["ingest"]
    create_markdown_artifact(key="pipeline-report", description="Last pipeline run", markdown="\n".join([
        "# Demand pipeline run",
        f"- **Ingested:** {ing['weeks_simulated']} week(s) from {ing['first_week']} ({ing['scenario']}), mean WAPE {ing['mean_wape']}",
        f"- **Open degradation alerts:** {', '.join(a['kind'] for a in alerts) or 'none'}",
        f"- **Retrained:** {report.get('candidate', 'no')}",
        f"- **Decision:** {'promoted' if report['promoted'] else 'kept champion'}" + (f" ({report['reason']})" if report.get("reason") else ""),
    ]))
    return report


if __name__ == "__main__":
    demand_pipeline.serve(name="daily", cron="0 6 * * *")
