"""FastAPI application: user API (/api/v1), ML-engineer API (/api/v1/mlops), /metrics.

    uvicorn app.main:app --reload          (from the backend/ folder)
"""

from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator

from app import errors
from app.api.v1 import dashboards, data, forecast, health, series
from app.api.v1.mlops import drift, jobs, metrics, models, pipeline, quality, runs, simulator
from app.config import get_settings
from app.core import hooks, monitor
from app.db import models as m
from app.db.session import new_session


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra fields (run_id, model_version, latency_ms) included."""

    EXTRA = ("run_id", "model_version", "latency_ms", "path", "status", "n_series")

    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        out.update({k: getattr(record, k) for k in self.EXTRA if hasattr(record, k)})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)
    app = FastAPI(title="Forecast Service", version="1.0", description="Weekly sales forecasts (Favorita) with an ML-engineer console.")
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["X-API-Key", "Content-Type"],
    )
    errors.install(app)

    user = APIRouter(prefix="/api/v1")
    for r in (health.router, forecast.router, series.router, data.router, dashboards.router):
        user.include_router(r)
    mlops = APIRouter(prefix="/api/v1/mlops")
    for r in (models.router, jobs.router, metrics.router, drift.router, quality.router, runs.router, simulator.router, pipeline.router):
        mlops.include_router(r)
    app.include_router(user)
    app.include_router(mlops)
    app.include_router(health.router)  # /health and /ready also at the root for Docker probes

    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

    # Built-in listeners. Monitoring code can never break serving: hooks.emit catches errors.
    hooks.register("after_ingest", monitor.on_after_ingest)

    access = logging.getLogger("app.access")

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        t0 = time.perf_counter()
        status, error = 500, None
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        except Exception as e:
            error = str(e)[:500]
            raise
        finally:
            ms = round((time.perf_counter() - t0) * 1000, 1)
            path = request.url.path
            if path.startswith("/api/"):
                access.info("request", extra={"path": path, "status": status, "latency_ms": ms})
                try:
                    with new_session() as s:
                        s.add(m.RequestLog(path=path[:256], method=request.method, status=status, latency_ms=ms, error=error))
                        s.commit()
                except Exception:  # noqa: BLE001 - telemetry must not break requests
                    access.exception("request_log write failed")

    return app


app = create_app()
