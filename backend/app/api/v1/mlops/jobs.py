"""Retrain and compare jobs."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import jobs
from app.db import models as m
from app.db.session import get_session
from app.deps import Caller, ml_engineer, rate_limit
from app.errors import ApiError
from app.schemas.api import CompareRequest, RetrainRequest

router = APIRouter(prefix="/jobs", tags=["mlops: jobs"])


@router.post("/retrain", status_code=202, dependencies=[Depends(rate_limit("retrain", 60))])
def retrain(body: RetrainRequest, background: BackgroundTasks, _: Caller = Depends(ml_engineer)):
    params = body.model_dump(mode="json")
    job_id = jobs.create("retrain", params)
    background.add_task(jobs.run_retrain, job_id, params)
    return {"job_id": job_id, "status": "queued"}


@router.post("/compare", dependencies=[Depends(rate_limit("compare", 10))])
def compare(body: CompareRequest, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    candidate = body.candidate
    if candidate is None:
        newest = session.execute(
            select(m.ModelVersion.version).where(m.ModelVersion.status == "candidate").order_by(m.ModelVersion.created_at.desc()).limit(1)
        ).scalar()
        if newest is None:
            raise ApiError(404, "no_candidate", "no candidate model to compare")
        candidate = newest
    if session.get(m.ModelVersion, candidate) is None:
        raise ApiError(404, "model_not_found", f"unknown model version {candidate}")
    return jobs.compare(candidate, body.weeks)


@router.get("/{job_id}")
def get_job(job_id: str, session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    job = session.get(m.Job, job_id)
    if job is None:
        raise ApiError(404, "job_not_found", f"unknown job {job_id}")
    return {"job_id": job.id, "kind": job.kind, "status": job.status, "params": job.params, "created_at": job.created_at,
            "finished_at": job.finished_at, "result": job.result, "logs": job.logs}
