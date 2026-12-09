"""Tiny event bus: the extension point for monitoring.

    from app.core import hooks
    hooks.register("after_forecast", my_listener)   # fn(payload: dict) -> None

Events: after_forecast, after_ingest, after_train, after_promote.
Listener exceptions are caught and logged, so monitoring can never break serving.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable

log = logging.getLogger(__name__)

EVENTS = ("after_forecast", "after_ingest", "after_train", "after_promote")
_listeners: dict[str, list[Callable[[dict], None]]] = defaultdict(list)


def register(event: str, fn: Callable[[dict], None]) -> None:
    if event not in EVENTS:
        raise ValueError(f"unknown event {event!r}; choose from {EVENTS}")
    _listeners[event].append(fn)


def clear() -> None:
    _listeners.clear()


def emit(event: str, payload: dict) -> None:
    for fn in list(_listeners.get(event, [])):
        try:
            fn(payload)
        except Exception:  # noqa: BLE001 - a listener must never break the caller
            log.exception("hook listener failed", extra={"event": event, "listener": getattr(fn, "__name__", str(fn))})
