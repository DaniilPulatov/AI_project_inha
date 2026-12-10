"""Train the global weekly LightGBM model (logic from INHA_AI_project.ipynb).

Steps: raw data -> core.features.build_training_table -> split BY DATE (last
--weeks-val weeks = validation, no shuffle) -> LGBMRegressor with a Tweedie objective
on raw weekly sales, early stopping -> metrics (RMSLE, WAPE, MASE, relative MASE, naive baseline) -> refit on
all rows with best_iteration x 1.1 -> artifact -> registry (status 'candidate')
and feature_reference.

    python -m ml.train                         # data from DATABASE_URL, register as candidate
    python -m ml.train --promote               # ... and make it the champion
    python -m ml.train --source csv --no-register   # straight from data/*.csv, no DB
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from app.config import get_settings
from app.core import features as F
from app.core import hooks, metrics, registry
from app.core.predictor import predict_sales

from ml import data
from ml.export_reference import reference_rows

log = logging.getLogger("ml.train")

TARGET_TRANSFORM = "none"  # the model predicts raw sales (see predictor.predict_sales)

# Hyper-parameters from the notebooks. Tweedie on raw sales beat log1p + MSE on WAPE
# in Model_Comparison.ipynb (WAPE 0.070 vs 0.078); variance power 1.3 suits weekly
# sales with some zero weeks and very skewed volumes (valid range: 1 < p < 2).
PARAMS: dict = dict(
    objective="tweedie", tweedie_variance_power=1.3,
    n_estimators=3000, learning_rate=0.03, num_leaves=31, min_child_samples=50, subsample=0.8,
    subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0, random_state=42, verbose=-1,
)


@dataclass
class TrainConfig:
    source: str = "db"  # db | csv
    data_dir: Path | None = None
    train_end: str | None = None  # last week (date) the model may see; default: all data
    window_weeks: int | None = None  # train only on the last N weeks (features still use older history)
    weeks_val: int = 8
    early_stopping: int = 100
    model_dir: Path | None = None
    register: bool = True
    promote: bool = False


def split_by_date(table: pd.DataFrame, weeks_val: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    val_start = table["date"].max() - pd.Timedelta(weeks=weeks_val - 1)
    return table[table["date"] < val_start], table[table["date"] >= val_start]


def interval_quantiles(val: pd.DataFrame, pred_log: np.ndarray, lo: float = 0.1, hi: float = 0.9) -> dict[str, list[float]]:
    """Conformal-style 80% band: per-family quantiles of validation log residuals."""
    res = pd.DataFrame({"family": val["family"].astype(str).to_numpy(), "r": val["target_log"].to_numpy() - pred_log})
    q = res.groupby("family")["r"].quantile([lo, hi]).unstack()
    return {f: [float(a), float(b)] for f, (a, b) in q.iterrows()}


def build_table(cfg: TrainConfig, raw: data.RawData) -> pd.DataFrame:
    daily = raw.daily
    if cfg.train_end:
        daily = daily[daily["date"] <= pd.Timestamp(cfg.train_end)]
    table = F.build_training_table(daily, raw.holidays, raw.oil, raw.stores)
    if cfg.window_weeks:
        table = table[table["date"] > table["date"].max() - pd.Timedelta(weeks=cfg.window_weeks)]
    return F.set_categories(table, {c: sorted(table[c].unique().tolist()) for c in F.CAT_COLS}).reset_index(drop=True)


def train(cfg: TrainConfig, say: Callable[[str], None] = print) -> dict:
    settings = get_settings()
    model_dir = cfg.model_dir or settings.model_dir
    say(f"loading raw data from {cfg.source}")
    raw = data.load(cfg.source, cfg.data_dir)
    if raw.daily.empty:
        raise SystemExit("no sales rows found: run `make seed` first (or use --source csv)")
    table = build_table(cfg, raw)
    feats = F.feature_columns(H=1)
    categories = {c: table[c].cat.categories.tolist() for c in F.CAT_COLS}
    say(f"training table: {len(table):,} rows, {table['date'].min().date()} .. {table['date'].max().date()}, {len(feats)} features")

    # ---- 1. validation fit with early stopping
    tr, val = split_by_date(table, cfg.weeks_val)
    model = lgb.LGBMRegressor(**PARAMS)
    model.fit(
        tr[feats], tr["sales"], eval_X=(val[feats],), eval_y=(val["sales"],),
        categorical_feature=F.CAT_COLS,
        callbacks=[lgb.early_stopping(cfg.early_stopping, verbose=False), lgb.log_evaluation(0)],
    )
    best = int(model.best_iteration_ or PARAMS["n_estimators"])
    pred, pred_log = predict_sales({"model": model, "target_transform": TARGET_TRANSFORM}, val[feats])
    ev = val[F.KEY + ["sales"]].copy()
    ev["prediction"] = pred
    ev["naive_prediction"] = np.expm1(val["sales_lag_1"].fillna(0))
    val_metrics = metrics.evaluate(ev, metrics.mase_scale(tr))
    val_metrics.update(best_iteration=best, val_start=str(val["date"].min().date()), val_end=str(val["date"].max().date()))
    say(f"validation: best_iteration={best} " + ", ".join(f"{k}={val_metrics[k]}" for k in ("rmsle", "wape", "mase", "rel_mase", "naive_rmsle")))

    # ---- 2. refit on all data with best_iteration x 1.1
    final = lgb.LGBMRegressor(**{**PARAMS, "n_estimators": max(1, int(best * 1.1))})
    final.fit(table[feats], table["sales"], categorical_feature=F.CAT_COLS)
    say(f"refit on all {len(table):,} rows with {final.n_estimators} trees")
    # Reference for the predictor regression test: the served model on the validation
    # rows (seen in the refit, so this is NOT a holdout score).
    regression = {"val_start": val_metrics["val_start"], "val_end": val_metrics["val_end"],
                  "rmsle_final_on_val": metrics.rmsle(val["sales"], predict_sales({"model": final, "target_transform": TARGET_TRANSFORM}, val[feats])[0])}

    version = registry.new_version()
    artifact = {
        "version": version,
        "model": final,
        "feature_list": feats,
        "categories": categories,
        "H": 1,
        "target_transform": TARGET_TRANSFORM,
        "train_start": table["date"].min().date(),
        "train_end": table["date"].max().date(),
        "feature_version": F.FEATURE_VERSION,
        "code_version": registry.git_hash(),
        "metrics": val_metrics,
        "params": {**PARAMS, "n_estimators": final.n_estimators, "weeks_val": cfg.weeks_val},
        "best_iteration": best,
        "regression_check": regression,
        "interval_quantiles": interval_quantiles(val, pred_log),
        "mase_scale": metrics.mase_scale(table).astype({"store_nbr": int, "family": str}),
        # training distribution for drift; stored in the artifact so any registration can write it
        "feature_reference": reference_rows(version, table, feats),
    }
    path = registry.save_artifact(artifact, Path(model_dir))
    say(f"artifact written to {path}")

    status = ("champion" if cfg.promote else "candidate") if cfg.register else "unregistered"
    if cfg.register:
        from app.db.session import new_session

        with new_session() as s:
            registry.register(s, artifact, path, status=status)
        say(f"registered {version} as {status}")
    tracking = log_to_mlflow(artifact, path, cfg, status, say)
    hooks.emit("after_train", {"model_version": version, "metrics": val_metrics})
    return {"version": version, "artifact_path": str(path), "metrics": val_metrics, **tracking}


def log_to_mlflow(artifact: dict, path: Path, cfg: TrainConfig, status: str, say: Callable[[str], None]) -> dict:
    """One MLflow run per trained version: params, validation metrics, the artifact folder.
    Only when MLFLOW_TRACKING_URI is set. The DB registry stays the source of truth for serving."""
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        return {}
    try:
        import mlflow

        mlflow.set_experiment("demandops")
        with mlflow.start_run(run_name=artifact["version"]) as run:
            mlflow.set_tags({"version": artifact["version"], "status": status, "code_version": artifact["code_version"],
                             "feature_version": str(artifact["feature_version"]), "source": cfg.source})
            mlflow.log_params({**artifact["params"], "train_start": artifact["train_start"], "train_end": artifact["train_end"],
                               "window_weeks": cfg.window_weeks, "n_features": len(artifact["feature_list"])})
            mlflow.log_metrics({k: float(v) for k, v in artifact["metrics"].items()
                                if isinstance(v, int | float) and not isinstance(v, bool) and np.isfinite(v)})
            mlflow.log_artifacts(str(path.parent), artifact_path="model")
        say(f"logged to MLflow run {run.info.run_id}")
        return {"mlflow_run_id": run.info.run_id, "mlflow_experiment_id": run.info.experiment_id}
    except Exception as e:  # noqa: BLE001 - tracking is a bonus; a trained, registered model must not be lost over it
        say(f"MLflow logging failed: {e}")
        return {}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", choices=["db", "csv"], default="db")
    p.add_argument("--data-dir", type=Path, help="folder with the Kaggle CSVs (for --source csv)")
    p.add_argument("--train-end", help="YYYY-MM-DD, ignore data after this date")
    p.add_argument("--window-weeks", type=int)
    p.add_argument("--weeks-val", type=int, default=8)
    p.add_argument("--model-dir", type=Path, help="default: MODEL_DIR env or ./artifacts")
    p.add_argument("--no-register", action="store_true", help="only write the artifact, do not touch the DB")
    p.add_argument("--promote", action="store_true", help="register as champion right away")
    p.add_argument("--result-json", action="store_true", help="print the result as one JSON line on stdout (used by the retrain job)")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    cfg = TrainConfig(a.source, a.data_dir, a.train_end, a.window_weeks, a.weeks_val, 100, a.model_dir, not a.no_register, a.promote)
    if a.result_json:  # progress to stderr, result alone on stdout
        result = train(cfg, say=lambda msg: print(msg, file=sys.stderr, flush=True))
        print(json.dumps(result, default=str))
    else:
        train(cfg)


if __name__ == "__main__":
    main()
