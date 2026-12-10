# Xojiakbar Sagatov — Model Serving, Monitoring and Simulation

**Responsibility:** the system that serves forecasts and monitors model performance in simulated production.

## 1. Architecture

```
Browser (React UI) ──► FastAPI ──► predictor (features.py + champion model) ──► PostgreSQL
                          ▲                                                      │
simulator ── HTTP ────────┘        monitoring (metrics, drift, alerts) ◄─────────┘
```

## 2. Serving forecasts (`backend/app/`)

### How one forecast is made (`core/forecasting.py`, `core/predictor.py`)

1. The user picks stores, families and the origin week (default: the newest complete week).
2. The champion model is loaded (cached until a new champion is promoted).
3. Series the model cannot handle (e.g. an unknown store) are skipped and reported.
4. 60 weeks of history are loaded and feature rows are built with the shared `features.py`.
5. The model predicts sales for the next week; values are clipped at 0.
6. Each forecast gets an **80 % interval** (`lower` / `upper`) and the **naive baseline** (last week's sales).
7. The run, its predictions and a feature snapshot are stored. Latency and model version are logged.

**Idempotency:** the same origin week, model and series return the stored run instead of computing it again.

### User API (`/api/v1`)

| Endpoint | Purpose |
|---|---|
| `POST /forecast`, `GET /forecast`, `GET /forecast/{run_id}` | Create, list and read forecasts; CSV download |
| `GET /stores`, `/families`, `/series`, `/weeks/latest` | Choices for the forecast form |
| `GET /dashboards/...` | Overview, series explorer, movers & anomalies, seasonality, holiday/promotion impact, accuracy for users, **explanation (SHAP drivers per forecast)** |
| `POST /sales`, `/holidays`, `/oil` | Data ingestion: validated with Pydantic, upserted (no duplicates), late data counted |
| `GET /health`, `/ready` | Liveness and readiness (database + model loaded) |

Errors always come back in one JSON format with a code and message.

### Web UI (`frontend/`, React + TypeScript)

- **User app:** New forecast (wizard with data checks) → Results (tabs: Overview, Series explorer, Movers,
  Seasonality & calendar, Why this forecast, Forecast quality, Planning with order quantities) → Saved runs.
- **ML Console** (ML-engineer key only): Registry, Accuracy, Drift, Data quality, Runs & latency,
  Retrain / jobs, Alerts, Simulator.

## 3. Monitoring (`backend/app/core/monitor.py`, `drift.py`)

Runs automatically when actual sales arrive (`after_ingest` hook) and on demand.

| Check | How |
|---|---|
| **Accuracy** | Stored predictions are joined with actuals (`prediction_vs_actual` view). Per week: WAPE, MASE, relative MASE, bias, RMSLE — overall, per store and per family, compared with naive |
| **Feature drift** | PSI and KS of recent features vs the training distribution of the champion |
| **Target drift** | Recent sales level vs the training maximum |
| **Data quality** | Missing series, incomplete weeks, late data, NaN share at inference vs training, unknown series |
| **Operations** | Every request logged (`request_log`) with latency and status; Prometheus metrics at `/metrics` |

### Alert rules (thresholds editable at runtime in the ML Console)

| Alert | Fires when |
|---|---|
| `wape` | rolling 4-week WAPE > 1.2 × validation WAPE for 2 weeks in a row |
| `rel_mase` | model worse than naive (relative MASE > 1) for 2 weeks |
| `bias` | \|bias\| > 5 % for 2 weeks (critical) |
| `feature_drift` | PSI > 0.2 on an important feature |
| `target_level` | recent sales above the training maximum |
| `missing_series`, `incomplete_week`, `nan_share` | data quality problems |

Alerts are stored in the database, shown in ML Console → Alerts and can be acknowledged.

## 4. Simulated production (`simulator/`)

### Seeding (`seed.py`, `make seed`)

Loads the CSVs into PostgreSQL (fast `COPY` + upsert, row counts verified), builds the feature store, and
**holds back the last 16 weeks** (2017-04-30 .. 2017-08-13). These weeks act as the "future".

### Replay (`simulate.py`, ML Console → Simulator)

For each simulated week *t → t+1*:

1. Post the **planned promotions** of week *t+1* (sales empty).
2. **Forecast** week *t+1* — at this moment the database has sales only up to *t*.
3. Post the **real sales** of *t+1* (with the scenario's fault applied).
4. Monitoring scores the stored forecast against the actuals, updates drift and checks alerts.

The forecast is stored **before** the actuals exist, so accuracy is measured honestly, as in real life.

### Scenarios (`scenarios.yaml`)

| Scenario | What it simulates | Shows up in |
|---|---|---|
| `normal` | Real data, unchanged | True accuracy |
| `level_shift` | All sales × 1.4 | WAPE, bias, target drift alerts |
| `promo_surge` | Promotions × 3 | Feature drift |
| `missing_data` | Stores send nothing / missing days | Data quality alerts |
| `late_actuals` | Actuals arrive 2 weeks late | Late data, delayed metrics |
| `holiday_shock` | Unexpected national event | Holiday features, accuracy |
| `new_series` | Unknown store appears | Skipped series (422) |

Faults start at week 3, so the first weeks are clean and the change is visible in the charts.

**Reset to start** (button or `--rewind`) deletes all simulated weeks, forecasts, metrics and alerts and returns
to the seed cutoff, so different scenarios can be compared on the same weeks.

## 5. Demo

1. ML Console → Simulator → `normal`, 8 weeks → accuracy stays near the validation WAPE, no alerts.
2. Reset to start → `level_shift`, 8 weeks → from week 3 WAPE and bias rise → alerts fire.
3. The user side shows the same effect: forecasts now use the shifted data in their lags.
