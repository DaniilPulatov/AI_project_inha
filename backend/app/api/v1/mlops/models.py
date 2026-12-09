"""Model registry: list, champion, promote, rollback."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import registry
from app.core.predictor import predictor
from app.db import models as m
from app.db.session import get_session
from app.deps import Caller, ml_engineer
from app.errors import ApiError

router = APIRouter(prefix="/models", tags=["mlops: models"])


def model_out(v: m.ModelVersion) -> dict:
    return {
        "version": v.version, "status": v.status, "created_at": v.created_at, "artifact_path": v.artifact_path,
        "train_start": v.train_start, "train_end": v.train_end, "val_metrics": v.val_metrics,
        "feature_list": v.feature_list, "params": v.params,
        "n_categories": {k: len(c) for k, c in (v.categories or {}).items()},
    }


@router.get("")
def list_models(session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    rows = session.execute(select(m.ModelVersion).order_by(m.ModelVersion.created_at.desc())).scalars()
    return [model_out(v) for v in rows]


@router.get("/champion")
def champion(session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    v = registry.champion(session)
    if v is None:
        raise ApiError(404, "no_champion", "no champion model registered")
    art = predictor.artifact(session)
    return {**model_out(v), "artifact": {"H": art["H"], "target_transform": art["target_transform"],
                                         "feature_version": art.get("feature_version"), "code_version": art.get("code_version"),
                                         "best_iteration": art.get("best_iteration")}}


@router.post("/rollback")
def rollback(session: Session = Depends(get_session), who: Caller = Depends(ml_engineer)):
    try:
        v = registry.rollback(session, who.name)
    except LookupError as e:
        raise ApiError(409, "no_previous_champion", str(e)) from e
    return model_out(v)


@router.post("/{version}/promote")
def promote(version: str, session: Session = Depends(get_session), who: Caller = Depends(ml_engineer)):
    try:
        v = registry.promote(session, version, who.name)
    except LookupError as e:
        raise ApiError(404, "model_not_found", str(e)) from e
    return model_out(v)
