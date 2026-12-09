"""Shared FastAPI dependencies: API-key auth with roles, simple rate limits."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from fastapi import Depends, Header

from app.config import get_settings
from app.errors import ApiError


@dataclass(frozen=True)
class Caller:
    role: str  # user | ml_engineer
    name: str  # first 6 chars of the key, for audit columns (requested_by, promoted_by)


def caller(x_api_key: str | None = Header(None, alias="X-API-Key")) -> Caller:
    keys = get_settings().api_keys
    if not x_api_key or x_api_key not in keys:
        raise ApiError(401, "unauthorized", "missing or invalid X-API-Key header")
    return Caller(role=keys[x_api_key], name=f"{keys[x_api_key]}:{x_api_key[:6]}")


def ml_engineer(c: Caller = Depends(caller)) -> Caller:
    if c.role != "ml_engineer":
        raise ApiError(403, "forbidden", "this endpoint needs an ml_engineer API key")
    return c


_last_call: dict[str, float] = {}
_rl_lock = threading.Lock()


def rate_limit(name: str, seconds: float):
    """Dependency: at most one call per `seconds` for this endpoint (process-wide)."""

    def check() -> None:
        with _rl_lock:
            now = time.monotonic()
            if now - _last_call.get(name, -1e9) < seconds:
                raise ApiError(429, "rate_limited", f"{name} can be called once every {seconds:.0f}s")
            _last_call[name] = now

    return check


def demo_only() -> None:
    if not get_settings().demo_mode:
        raise ApiError(404, "not_found", "demo endpoints are disabled (set DEMO_MODE=true)")
