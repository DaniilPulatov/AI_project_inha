"""Liveness and readiness probes (no API key needed)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.predictor import predictor
from app.db.session import get_session

router = APIRouter(tags=["health"])


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready(session: Session = Depends(get_session)):
    checks = {"db": False, "model": None}
    try:
        session.execute(text("SELECT 1"))
        checks["db"] = True
        checks["model"] = predictor.artifact(session)["version"]
    except Exception as e:  # noqa: BLE001 - report, do not crash the probe
        checks["error"] = str(e)[:200]
    ok = checks["db"] and checks["model"] is not None
    return JSONResponse(status_code=200 if ok else 503, content={"ready": ok, **checks})
