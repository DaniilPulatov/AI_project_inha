"""Start/stop the simulator from the ML Console (DEMO_MODE only).

The simulator runs in a background thread and talks to this same API over HTTP,
exactly like the command-line version (simulator/simulate.py).
"""

from __future__ import annotations

import logging
import sys
import threading

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import ROOT, get_settings
from app.core import rewind
from app.db.session import get_session
from app.deps import Caller, demo_only, ml_engineer, rate_limit
from app.errors import ApiError
from app.schemas.api import SimulatorStart

router = APIRouter(prefix="/simulator", tags=["mlops: simulator"], dependencies=[Depends(demo_only)])
log = logging.getLogger(__name__)

_state: dict = {"thread": None, "stop": None, "last": None, "error": None, "params": None}


def _run(params: SimulatorStart, key: str, stop: threading.Event) -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from simulator import simulate as sim

    try:
        sc = sim.load_scenario(params.scenario)
        _state["last"] = sim.simulate(sim.Api(get_settings().api_url, key), ROOT / "data", sc, params.weeks, params.speed, params.seed, stop)
    except Exception as e:  # noqa: BLE001 - shown in /status
        log.exception("simulator failed")
        _state["error"] = str(e)[:500]


@router.post("/start", dependencies=[Depends(rate_limit("simulator", 5))])
def start(body: SimulatorStart, _: Caller = Depends(ml_engineer)):
    t = _state["thread"]
    if t is not None and t.is_alive():
        raise ApiError(409, "simulator_running", "the simulator is already running; stop it first")
    stop = threading.Event()
    _state.update(stop=stop, last=None, error=None, params=body.model_dump())
    # the simulator calls this API like any client, using an ml_engineer key from API_KEYS
    key = next(k for k, role in get_settings().api_keys.items() if role == "ml_engineer")
    _state["thread"] = threading.Thread(target=_run, args=(body, key, stop), daemon=True)
    _state["thread"].start()
    return status()


@router.post("/stop")
def stop(_: Caller = Depends(ml_engineer)):
    if _state["stop"] is not None:
        _state["stop"].set()  # the loop stops after the current week
    return status()


@router.post("/reset")
def reset(session: Session = Depends(get_session), _: Caller = Depends(ml_engineer)):
    """Delete everything the simulator produced, back to the seed cutoff (see app.core.rewind)."""
    t = _state["thread"]
    if t is not None and t.is_alive():
        raise ApiError(409, "simulator_running", "stop the simulator before resetting")
    try:
        result = rewind.rewind(session)
    except LookupError as e:
        raise ApiError(409, "no_seed_cutoff", str(e)) from e
    _state.update(last=None, error=None, params=None)
    return result


@router.get("/status", dependencies=[Depends(ml_engineer)])
def status():
    t = _state["thread"]
    return {"running": bool(t is not None and t.is_alive()), "params": _state["params"], "summary": _state["last"], "error": _state["error"]}
