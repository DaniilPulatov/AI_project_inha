# Forecast Service

This service forecasts weekly sales for the Kaggle *Store Sales (Favorita)* dataset: 54 stores × 33 families = 1,782 series.
It has:

- an API for business users, with dashboards
- an ML-engineer API and console: registry, accuracy, drift, data quality, retraining and alerts
- a PostgreSQL feature store
- a simulator that replays weeks and injects faults

The model is a global LightGBM regressor with a Tweedie objective. It predicts next week's sales.
The logic comes from `INHA_AI_project.ipynb`; `Model_Comparison.ipynb` compares baseline, LightGBM, MLP and LSTM.

```
Browser (React)  ──►  FastAPI  ──►  app/core (features, predictor)  ──►  LightGBM artifact (artifacts/<version>/model.joblib)
  user app              │   │
  ML console            │   └──►  PostgreSQL: raw daily data, weekly_sales, feature_store, predictions, registry, metrics, alerts
Simulator  ─────────────┘                ▲ read-only role monitor_ro (for external read-only tools)
```

## Model and metric

- **Model: global LightGBM with a Tweedie objective** (`tweedie_variance_power=1.3`) on raw weekly sales.
- **Primary metric: WAPE** (`Σ|y − ŷ| / Σy`), compared with the naive "same as last week" forecast.
  Bias, MASE / relative MASE and RMSLE are reported too.

Why: WAPE weights errors by volume, as the business does, and works with zero-sales weeks.
In `Model_Comparison.ipynb`, LightGBM (Tweedie) had the best WAPE: 0.070, vs 0.078 for LightGBM on log1p,
0.085 for an MLP, 0.099 for an LSTM and 0.095 for naive. Tweedie fits zero weeks plus skewed volumes,
and it predicts the mean, so totals are unbiased. In the service, the Tweedie champion `v20261207-173732`
reached WAPE 0.095 vs 0.100 for the previous log1p model on the same validation window.
Details and full tables: [Overview.md, section 7.1](Overview.md#71-model-and-metric-selection).

## Layout

| Path | What |
|---|---|
| `backend/app/core/features.py` | **The only place where features are computed.** Training, the API and the simulator all use it. |
| `backend/app/core/predictor.py` | Loads the champion model, builds target-week rows from 60 weeks of history and predicts. |
| `backend/app/core/metrics.py`, `drift.py` | Pure metric functions: WAPE, MASE, relative MASE, RMSLE, bias, PSI, KS. |
| `backend/app/core/monitor.py` | Weekly accuracy, drift, data quality and alert rules. |
| `backend/app/api/v1/…`, `…/mlops/…` | User API and ML-engineer API. |
| `backend/alembic/` | Migrations for all tables, the `prediction_vs_actual` view and the `monitor_ro` role. |
| `ml/train.py` | Training CLI (the notebook as a script). |
| `ml/evaluate.py` | Candidate vs champion vs naive comparison on the same holdout. |
| `simulator/seed.py`, `simulate.py`, `scenarios.yaml` | Load the CSVs; replay weeks with faults. |
| `frontend/` | React + Vite + TypeScript + Tailwind + TanStack Query + ECharts. |
| `data/` | The Kaggle CSVs (git-ignored; download them, see Quick start). |
| `artifacts/` | Trained models, one folder per version. Git-ignored. |

## Changes vs. the notebook

These are documented at the top of `features.py` and needed for correct serving:

1. **Transactions are no longer a feature.** The notebook merged the *same* week's transactions, which are unknown when forecasting.
   That is leakage, and the inner join also silently dropped rows.
2. **`holiday_prev_week` / `holiday_next_week` come from the holiday calendar.** They are no longer row shifts.
   A row shift needs next week's row, which does not exist at forecast time.
3. **`series_age` = weeks since the store's first sale.** It is no longer a `cumcount`, which depends on where the data window starts.
4. **Training drops incomplete target weeks.** For example, the partial last week (data ends on a Tuesday).
   Christmas weeks count as complete with 6 days, because stores are closed on 25 December.

The split and metrics are unchanged: last 8 weeks for validation, early stopping, then a refit on all data
with `best_iteration × 1.1` trees. The objective changed from log1p + MSE to Tweedie (see Model and metric).
`backend/tests/test_features.py` checks that every other column equals the notebook code exactly.

## Quick start (Docker)

Prerequisites: Python 3.11+, Docker, and the Kaggle CSVs. The data is not in git: download
`train.csv`, `stores.csv`, `oil.csv`, `holidays_events.csv` and `transactions.csv` from
<https://www.kaggle.com/competitions/store-sales-time-series-forecasting/data> into `forecast_service/data/`.

```bash
cd forecast_service
python -m venv .venv && source .venv/bin/activate   # make uses the active python
pip install -r backend/requirements-dev.txt
cp .env.example .env            # then change the passwords
docker compose up -d db         # PostgreSQL 16 on :5432
make migrate                    # create the tables (or let the api container do it on start)
make seed                       # load the CSVs (last 16 weeks held back for the simulator) and build the feature store
make train                      # train on the DB data, register as champion   (see "Training" below)
docker compose up -d --build    # api on :8000, frontend on :5173
```

Open <http://localhost:5173> and enter an API key from `API_KEYS` in `.env`:

- `dev-user-key` opens the forecast app.
- `dev-ml-key` also opens the ML Console.

The API docs are at <http://localhost:8000/docs>.

## Running without Docker for the app

You still need PostgreSQL. Start only the `db` service, or use your own server and set `DATABASE_URL`.

```bash
make migrate seed train          # inside the activated venv
make api                                   # uvicorn on :8000 with auto-reload
cd frontend && npm install && npm run dev  # Vite on :5173; it proxies /api to :8000
```

## Training

| Command | What it does |
|---|---|
| `make train` (= `python -m ml.train --promote`) | Trains on `sales_daily` from the DB and registers the version as **champion**. |
| `python -m ml.train` | Same, but registers the version as a *candidate*. Promote it in the ML Console or with `POST /api/v1/mlops/models/{v}/promote`. |
| `make train-csv` (= `python -m ml.train --source csv --no-register`) | Trains from `data/*.csv` directly. No DB needed. Writes only the artifact. |
| ML Console → Retrain | Runs the same script as a background job, then compares the candidate with the champion. |

Options: `--train-end 2017-06-25`, `--window-weeks 104`, `--weeks-val 8`, `--model-dir PATH`.

Artifacts go to `MODEL_DIR` (default `forecast_service/artifacts/`). Each version gets its own folder:

```
artifacts/v20261205-120000/
  model.joblib   # LightGBM model, feature_list (exact order), category levels, H, target transform,
                 # train date range, git hash, metrics, MASE scale, interval quantiles, feature reference
  meta.json      # the same metadata, human-readable
```

The registry stores the path *relative* to `MODEL_DIR`. A model trained on the host therefore also works inside the API container,
which mounts `./artifacts` at `/srv/artifacts`.
To use an artifact trained elsewhere, run `python -m simulator.seed --champion path/to/model.joblib`.
It copies the folder into `MODEL_DIR` and registers it.

Train **after** `make seed`. The seed holds back the last 16 weeks, and the simulator later replays those weeks as "new" data.
A model trained on the CSVs would already have seen them.

## Simulator (demo)

```bash
make simulate                                   # level_shift scenario, 8 weeks
python -m simulator.simulate --scenario promo_surge --weeks 6 --speed 2
python -m simulator.simulate --live 10          # one simulated week every 10 s (presentations)
docker compose --profile demo up simulator
```

Each week the simulator:

1. forecasts week t+1
2. posts the real daily sales for t+1 (with the fault applied; `normal` sends them unchanged)
3. waits until metrics, drift and alerts are updated

Runs continue after the last simulated week. **Reset to start** in the ML Console (or `--rewind`)
deletes all simulated weeks and returns to the seed cutoff, so scenarios can be compared on the same weeks.

The scenarios are listed in `simulator/scenarios.yaml`. CLI flags override them.

The demo story:

1. The `normal` scenario stays healthy.
2. `level_shift` makes the bias/WAPE alerts fire and the drift page light up.
3. Retrain in the ML Console. The candidate beats the champion.
4. Promote the candidate. The metrics recover.

The simulator page in the ML Console needs `DEMO_MODE=true`.

## Server deployment (MLflow + Prefect)

The server runs `docker-compose.yml` plus `docker-compose.server.yml` (the server's `.env` sets `COMPOSE_FILE`, so plain
`docker compose` uses both). Containers listen on 127.0.0.1 only; host nginx (`deploy/nginx.conf`, HTTPS by certbot) is the way in.

| URL | What | Login |
|---|---|---|
| `https://demandops.thrasherzone.uk` | Web app and API | API key from `API_KEYS` in the server `.env` |
| `https://mlflow.thrasherzone.uk` | MLflow: one run per trained model (params, metrics, artifact, promote decision) | `demandops` / `BASIC_AUTH_PASSWORD` |
| `https://prefect.thrasherzone.uk` | Prefect: the `demand-pipeline` flow, its runs and logs | same |

- **One database server:** Postgres holds the app database plus `mlflow` and `prefect` (created by `docker/initdb/02-mlops-dbs.sh`).
- **Pipeline** (`pipelines/flows.py`, container `pipeline`): daily at 06:00 UTC, or **Run** in the Prefect UI.
  Each run ingests the next held-back week(s) → monitoring → if a degradation alert (WAPE, relative MASE, bias, drift,
  target level) is open and no model was trained since: retrain → compare with the champion on the same weeks →
  promote automatically if the candidate, trained without the last 2 weeks, beats the champion on them (`jobs.should_promote`).
- **Demo run:** in Prefect, run `demand-pipeline` with `scenario=level_shift`, `weeks=4`, `start_week=0`. Alerts fire after
  2 shifted weeks, the pipeline retrains and promotes. Reset in ML Console → Simulator to replay.
- **Backups:** `demandops-backup.timer` dumps all databases nightly to `/var/backups/demandops/` (7 days kept).
- **Update the code:** copy the changed files to `/opt/demandops`, then `docker compose up -d --build`.

## How to add a feature

1. Compute it in `backend/app/core/features.py`. Only use information known before the target week:
   shift sales history by ≥ H, lag oil, and use the calendar freely.
2. Add the column to `feature_columns()` and bump `FEATURE_VERSION`.
3. Run `make features` to rebuild the feature store, then `make train`.
The parity test (`test_parity_history_window_vs_training_table`) proves that serving and training still agree.

## Tests and lint

```bash
make test    # pytest: synthetic data, SQLite, stub model (no real training)
make lint    # ruff
```
