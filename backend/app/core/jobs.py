"""Background jobs (retrain) recorded in the jobs table.

Training runs in a separate process (python -m ml.train) so a long fit never
blocks the API workers; its log output is stored with the job.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import uuid
from datetime import UTC, datetime

from app.config import ROOT
from app.db import models as m
from app.db.session import new_session

log = logging.getLogger(__name__)


def create(kind: str, params: dict) -> str:
    job_id = str(uuid.uuid4())
    with new_session() as s:
        s.add(m.Job(id=job_id, kind=kind, status="queued", params=params, logs=""))
        s.commit()
    return job_id


def _finish(job_id: str, status: str, logs: str, result: dict | None) -> None:
    with new_session() as s:
        job = s.get(m.Job, job_id)
        job.status, job.logs, job.result = status, logs[-20000:], result
        job.finished_at = datetime.now(UTC)
        s.commit()


def run_retrain(job_id: str, params: dict) -> None:
    """Run ml.train in a subprocess, then compare the candidate with the champion."""
    with new_session() as s:
        s.get(m.Job, job_id).status = "running"
        s.commit()
    cmd = [sys.executable, "-m", "ml.train", "--result-json"]
    if params.get("train_end"):
        cmd += ["--train-end", str(params["train_end"])]
    if params.get("window_weeks"):
        cmd += ["--window-weeks", str(params["window_weeks"])]
    cmd += ["--weeks-val", str(params.get("weeks_val", 8))]
    try:
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=3 * 3600)
    except Exception as e:  # noqa: BLE001
        _finish(job_id, "failed", str(e), None)
        return
    logs = proc.stderr + proc.stdout
    if proc.returncode != 0:
        _finish(job_id, "failed", logs, None)
        return
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    try:
        result["comparison"] = compare(result["version"], params.get("weeks_val", 8))
    except Exception as e:  # noqa: BLE001 - comparison is a bonus; the candidate exists anyway
        log.exception("comparison failed")
        result["comparison_error"] = str(e)
    _finish(job_id, "done", logs, result)


def compare(candidate: str, weeks: int) -> dict:
    """Candidate vs champion vs naive on the same recent holdout from the DB."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))  # the `ml` package lives next to backend/
    from app.core import registry
    from app.core.predictor import predictor
    from ml import data, evaluate
    from ml.train import TrainConfig, build_table

    with new_session() as s:
        champ = registry.champion(s)
        arts = {"candidate": predictor.artifact(s, candidate)}
        if champ is not None and champ.version != candidate:
            arts["champion"] = predictor.artifact(s, champ.version)
    table = build_table(TrainConfig(), data.load("db"))
    out = evaluate.compare(arts, table, weeks)
    out["versions"] = {k: a["version"] for k, a in arts.items()}
    # A model refit on all data has seen the most recent weeks: say so instead of hiding it.
    holdout_start = out["holdout"]["start"]
    out["seen_holdout"] = {k: str(a["train_end"]) >= holdout_start for k, a in arts.items()}
    if "champion" in out:
        out["candidate_better"] = bool(out["candidate"]["wape"] < out["champion"]["wape"])
    return out


# --------------------------------------------------------------------------- automated lifecycle
# Alerts a new model can fix. Data-feed alerts (missing_series, incomplete_week, nan_share) need a feed fix, not a retrain.
RETRAIN_ON = ("wape", "rel_mase", "bias", "feature_drift", "target_level")


def degradation_alerts(session) -> list[m.Alert]:
    """Open degradation alerts raised after the newest trained model, i.e. not yet answered by a retrain."""
    from sqlalchemy import func, select

    q = select(m.Alert).where(m.Alert.kind.in_(RETRAIN_ON), m.Alert.acknowledged.is_(False))
    newest_model = session.scalar(select(func.max(m.ModelVersion.created_at)))
    if newest_model is not None:
        q = q.where(m.Alert.created_at > newest_model)
    return list(session.execute(q.order_by(m.Alert.id)).scalars())


def should_promote(candidate_val_wape: float, comparison: dict) -> tuple[bool, str]:
    """Promote if the candidate beats the champion on the same recent weeks.
    Uses the candidate's validation WAPE (fit without those weeks), not its comparison score:
    the final refit has seen the holdout, which would favour the candidate.
    Naive is no bar: it is not a model we serve; the choice is champion vs candidate."""
    champ = comparison.get("champion")
    if champ is None:
        return True, "no champion to beat"
    if candidate_val_wape < champ["wape"]:
        return True, f"candidate WAPE {candidate_val_wape:.4f} < champion {champ['wape']:.4f}"
    return False, f"candidate WAPE {candidate_val_wape:.4f} >= champion {champ['wape']:.4f}"
