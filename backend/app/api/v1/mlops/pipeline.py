"""Pipeline runs: the Prefect flow runs of demand-pipeline, joined with the retrain jobs they started."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import models as m
from app.db.session import get_session
from app.deps import Caller, ml_engineer
from app.errors import ApiError

router = APIRouter(prefix="/pipeline", tags=["mlops: pipeline"])
FLOW = "demand-pipeline"


def prefect_runs(limit: int) -> tuple[list[dict], dict | None]:
    """(latest finished or running flow runs, next scheduled run) from the Prefect API."""
    s = get_settings()
    auth = tuple(s.prefect_api_auth.split(":", 1)) if s.prefect_api_auth else None
    with httpx.Client(base_url=s.prefect_api_url, auth=auth, timeout=10) as c:
        def query(state: dict, sort: str, n: int) -> list[dict]:
            r = c.post("/flow_runs/filter", json={"flows": {"name": {"any_": [FLOW]}}, "flow_runs": {"state": {"type": state}}, "sort": sort, "limit": n})
            r.raise_for_status()
            return r.json()

        past = query({"not_any_": ["SCHEDULED"]}, "EXPECTED_START_TIME_DESC", limit)
        upcoming = query({"any_": ["SCHEDULED"]}, "EXPECTED_START_TIME_ASC", 1)
    return past, (upcoming[0] if upcoming else None)


def _retrain(job: m.Job) -> dict:
    res = job.result or {}
    return {
        "job_id": job.id, "status": job.status, "candidate": res.get("version"),
        "decision": res.get("decision"), "reason": res.get("decision_reason"),
        "candidate_wape": (res.get("metrics") or {}).get("wape"),
        "champion_wape": ((res.get("comparison") or {}).get("champion") or {}).get("wape"),
        "mlflow_run_id": res.get("mlflow_run_id"), "mlflow_experiment_id": res.get("mlflow_experiment_id"),
    }


@router.get("/runs")
def runs(limit: int = 20, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    s = get_settings()
    if not s.prefect_api_url:
        return {"available": False, "runs": [], "next_run": None}
    try:
        past, upcoming = prefect_runs(min(limit, 100))
    except httpx.HTTPError as e:
        raise ApiError(502, "prefect_unreachable", f"could not read pipeline runs from Prefect: {e}") from e
    jobs = session.execute(select(m.Job).where(m.Job.kind == "retrain").order_by(m.Job.created_at.desc()).limit(500)).scalars()
    by_run = {j.params.get("flow_run_id"): j for j in jobs if j.params.get("flow_run_id")}
    return {
        "available": True, "prefect_ui": s.prefect_ui_url or None, "mlflow_ui": s.mlflow_ui_url or None,
        "next_run": upcoming and {"id": upcoming["id"], "expected_start_time": upcoming["expected_start_time"]},
        "runs": [{
            "id": r["id"], "name": r["name"], "state": r["state_name"], "state_type": r["state_type"],
            "start_time": r["start_time"] or r["expected_start_time"], "end_time": r["end_time"],
            "duration_s": r["total_run_time"], "parameters": r["parameters"],
            "retrain": _retrain(by_run[r["id"]]) if r["id"] in by_run else None,
        } for r in past],
    }
