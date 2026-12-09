# Run from forecast_service/. Python targets use $(PY): the python of the active
# virtualenv by default. Override with e.g. `make train PY=/path/to/python`.
PY ?= python
export PYTHONPATH := backend:.
-include .env
export

.PHONY: up down migrate seed features train train-csv simulate demo api test lint

up:            ## start db + api + frontend
	docker compose up -d --build

down:
	docker compose down

migrate:       ## apply Alembic migrations to DATABASE_URL
	$(PY) -m alembic -c backend/alembic.ini upgrade head

seed:          ## load CSVs (last 16 weeks held out) and build the feature store
	$(PY) -m simulator.seed --reset

features:      ## rebuild weekly_sales + feature_store from raw tables
	$(PY) -m app.core.build_features

train:         ## train from the DB, register and promote to champion
	$(PY) -m ml.train --promote

train-csv:     ## train straight from data/*.csv, artifact only (no DB)
	$(PY) -m ml.train --source csv --no-register

simulate:      ## replay 8 weeks with the level_shift fault (API must be running)
	$(PY) -m simulator.simulate --scenario level_shift --weeks 8

api:           ## run the API locally with auto-reload
	$(PY) -m uvicorn app.main:app --app-dir backend --reload --port 8000

test:
	$(PY) -m pytest backend/tests -q

lint:
	$(PY) -m ruff check backend ml simulator
