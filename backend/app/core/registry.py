"""Model artifacts on disk + the model_versions registry in the DB.

Artifact = one directory MODEL_DIR/<version>/ with
  model.joblib : dict with the fitted LGBMRegressor and everything needed to serve it
  meta.json    : the same metadata without the model (human readable)
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import hooks
from app.db import models as m
from app.db import repo

ARTIFACT_FILE = "model.joblib"
META_KEYS = (
    "version", "feature_list", "categories", "H", "target_transform", "train_start", "train_end",
    "feature_version", "code_version", "metrics", "params", "best_iteration", "interval_quantiles",
)


def new_version() -> str:
    return datetime.now(UTC).strftime("v%Y%m%d-%H%M%S")


def git_hash() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5, cwd=Path(__file__).parent)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def save_artifact(artifact: dict[str, Any], model_dir: Path) -> Path:
    out = model_dir / artifact["version"]
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, out / ARTIFACT_FILE)
    meta = {k: artifact[k] for k in META_KEYS if k in artifact}
    (out / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    return out / ARTIFACT_FILE


def load_artifact(path: str | Path) -> dict[str, Any]:
    """Load an artifact; a relative path is resolved against MODEL_DIR."""
    from app.config import get_settings

    path = Path(path)
    if not path.is_absolute():
        path = get_settings().model_dir / path
    return joblib.load(path)


# --------------------------------------------------------------------------- DB registry
def register(session: Session, artifact: dict[str, Any], path: Path, status: str = "candidate") -> m.ModelVersion:
    row = m.ModelVersion(
        version=artifact["version"],
        # stored relative to MODEL_DIR (e.g. "v2026.../model.joblib") so the same
        # registry row works on the host and inside the API container
        artifact_path=f"{artifact['version']}/{ARTIFACT_FILE}",
        train_start=artifact["train_start"],
        train_end=artifact["train_end"],
        val_metrics=artifact["metrics"],
        feature_list=artifact["feature_list"],
        categories=artifact["categories"],
        params=artifact["params"],
        status="candidate",
    )
    session.merge(row)
    if artifact.get("feature_reference"):
        repo.upsert(session, m.FeatureReference, artifact["feature_reference"], ["model_version", "feature_name"])
    session.commit()
    if status == "champion":
        promote(session, artifact["version"], by="train")
    return row


def champion(session: Session) -> m.ModelVersion | None:
    return session.execute(select(m.ModelVersion).where(m.ModelVersion.status == "champion")).scalar_one_or_none()


def promote(session: Session, version: str, by: str) -> m.ModelVersion:
    target = session.get(m.ModelVersion, version)
    if target is None:
        raise LookupError(f"unknown model version {version}")
    for row in session.execute(select(m.ModelVersion).where(m.ModelVersion.status == "champion")).scalars():
        row.status = "archived"
    target.status = "champion"
    session.add(m.ModelPromotion(version=version, promoted_by=by))
    session.commit()
    hooks.emit("after_promote", {"model_version": version, "by": by})
    return target


def rollback(session: Session, by: str) -> m.ModelVersion:
    """Undo the latest promotion: the previous (not rolled back) champion returns."""
    history = session.execute(
        select(m.ModelPromotion).where(m.ModelPromotion.rolled_back.is_(False)).order_by(m.ModelPromotion.id.desc())
    ).scalars().all()
    current = champion(session)
    previous = next((h for h in history[1:] if current is None or h.version != current.version), None)
    if not history or previous is None:
        raise LookupError("no previous champion to roll back to")
    history[0].rolled_back = True
    for row in session.execute(select(m.ModelVersion).where(m.ModelVersion.status == "champion")).scalars():
        row.status = "archived"
    target = session.get(m.ModelVersion, previous.version)
    target.status = "champion"
    session.commit()
    hooks.emit("after_promote", {"model_version": target.version, "by": by, "rollback": True})
    return target
