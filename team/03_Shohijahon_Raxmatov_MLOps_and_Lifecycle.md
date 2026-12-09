# Shohijahon Raxmatov — MLOps and Automated Model Lifecycle

**Responsibility:** infrastructure for experiment tracking, model management and retraining.

## 1. The model lifecycle

```
 train ──► register (candidate) ──► compare with champion ──► promote (champion) ──► serve
   ▲                                                                   │
   └────────────── retrain when monitoring raises alerts ◄─────────────┘
                                   rollback ◄── if the new champion is worse
```

## 2. Experiment tracking: every training run is recorded

Each training run (`ml/train.py`) creates a **new version** named by its timestamp (e.g. `v20261207-173732`)
and stores everything needed to reproduce and compare it.

**On disk** — `artifacts/<version>/` (`backend/app/core/registry.py`):

| File | Content |
|---|---|
| `model.joblib` | The fitted model + exact feature order, category levels, horizon, target transform, interval quantiles |
| `meta.json` | Same metadata without the model, human-readable |

**Metadata of every run:** hyperparameters, validation metrics (WAPE, MASE, relative MASE, RMSLE, bias,
naive WAPE), training date range, validation window, best iteration, **feature version** and **code version**
(git hash). The registry stores the artifact path relative to `MODEL_DIR`, so a model trained on a laptop also
works inside the Docker container.

**In the database** — table `model_versions`: version, status, path, metrics, parameters, dates.
Feature statistics of the training data are stored in `feature_reference` (used later for drift detection).

## 3. Model management: candidate → champion → rollback

Statuses: `candidate` (trained, not serving), `champion` (serving, exactly one), `archived` (previous champions).

| Action | How | What happens |
|---|---|---|
| Promote | ML Console → Registry, or `POST /api/v1/mlops/models/{version}/promote` | Old champion → archived, new one → champion; the promotion is logged in `model_promotions` with who did it |
| Rollback | ML Console → Registry, or `POST /api/v1/mlops/models/rollback` | The latest promotion is marked rolled back; the previous champion returns |
| Inspect | `GET /api/v1/mlops/models`, `/champion` | All versions with metrics and artifact details |

The API loads the champion on every forecast, so a promotion or rollback takes effect immediately,
without restarting anything.

## 4. Retraining pipeline

`backend/app/core/jobs.py`, ML Console → Retrain, or `POST /api/v1/mlops/jobs/retrain`:

1. A job row is created in the `jobs` table (`queued` → `running` → `done` / `failed`).
2. `ml.train` runs in a background process on the latest data in the database (options: training end date,
   window length, validation weeks).
3. The new version is registered as a **candidate**.
4. **Automatic comparison:** candidate vs champion vs naive on the same recent holdout
   (`POST /api/v1/mlops/jobs/compare`). The result says whether the candidate is better, and warns if a model
   has already seen the holdout weeks.
5. Logs and results are stored with the job (`GET /api/v1/mlops/jobs/{id}`).

The engineer then promotes the candidate if it is better. Rate limits stop accidental double retraining.

## 5. Event hooks

`backend/app/core/hooks.py` — a small event bus that connects the lifecycle steps:
`after_forecast`, `after_ingest`, `after_train`, `after_promote`. For example, `after_ingest` (new actual sales)
triggers feature refresh, metric recomputation and alert checks. A failing listener never breaks the request.

## 6. Infrastructure

| Part | Files | What it does |
|---|---|---|
| Containers | `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` | PostgreSQL + API + web UI with one command: `make up` |
| Database schema | `backend/alembic/versions/` | Versioned migrations: initial schema, monitoring views, read-only role, defaults; `make migrate` |
| Configuration | `.env`, `backend/app/config.py` | Database URL, API keys with roles, model folder, demo mode, alert thresholds; no secrets in code |
| Access control | `backend/app/deps.py` | API keys with roles `user` and `ml_engineer`; ML endpoints return 403 to users |
| Commands | `Makefile` | `up`, `migrate`, `seed`, `features`, `train`, `simulate`, `test`, `lint` |
| Quality | `backend/tests/`, `ruff.toml` | 37 pytest tests on synthetic data (features, metrics, API, database, simulator); `make test`, `make lint` |

## 7. Typical demo flow

```bash
make up         # start database, API and UI
make seed       # load data (last 16 weeks held back for the simulator)
make train      # train and promote the first champion
```

Then: run the simulator with a fault → alerts appear → ML Console → Retrain → compare → Promote →
accuracy recovers. If the new model is worse → Rollback.
