"""Shared test fixtures.

Tests never touch the real Kaggle data or a real trained model:
* `synthetic_dir` writes tiny Kaggle-format CSVs (3 stores x 3 families, ~80 weeks).
* `stub_artifact` fits a 20-tree LightGBM on that synthetic table so the serving path
  can be tested end-to-end in seconds. It is NOT the production model.
* The database is SQLite in a temp folder (the plan: SQLite only for unit tests).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

STORES = [1, 2, 3]
FAMILIES = ["BEVERAGES", "BREAD/BAKERY", "DAIRY"]
START, END = "2016-01-01", "2017-08-15"  # END is a Tuesday: the last week is partial, like the real data


def make_synthetic(out: Path, seed: int = 0) -> Path:
    rng = np.random.default_rng(seed)
    days = pd.date_range(START, END, freq="D")
    days = days[~((days.month == 12) & (days.day == 25))]  # stores closed on Christmas, like Favorita
    rows = []
    for s in STORES:
        for i, f in enumerate(FAMILIES):
            level = 50 * (s + i)
            season = 1 + 0.2 * np.sin(2 * np.pi * days.day_of_year / 365)
            promo = rng.integers(0, 5, len(days))
            sales = np.maximum(0, level * season * (1 + 0.05 * promo) + rng.normal(0, 5, len(days)))
            if s == 3:  # store 3 opens later (zeros before), like new Favorita stores
                sales = np.where(days < "2016-03-01", 0, sales)
            rows.append(pd.DataFrame({"date": days, "store_nbr": s, "family": f, "sales": sales.round(2), "onpromotion": promo}))
    train = pd.concat(rows, ignore_index=True)
    train.insert(0, "id", range(len(train)))
    train["date"] = train["date"].dt.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    train.to_csv(out / "train.csv", index=False)

    pd.DataFrame({"store_nbr": STORES, "city": ["Quito", "Quito", "Guayaquil"], "state": ["Pichincha", "Pichincha", "Guayas"],
                  "type": ["D", "A", "B"], "cluster": [13, 5, 6]}).to_csv(out / "stores.csv", index=False)
    oil_days = pd.bdate_range(START, END)
    pd.DataFrame({"date": oil_days.strftime("%Y-%m-%d"), "dcoilwtico": (45 + np.cumsum(rng.normal(0, 0.5, len(oil_days)))).round(2)}
                 ).to_csv(out / "oil.csv", index=False)
    pd.DataFrame([
        ("2016-01-01", "Holiday", "National", "Ecuador", "Primer dia del ano", "False"),
        ("2016-05-24", "Holiday", "National", "Ecuador", "Batalla de Pichincha", "False"),
        ("2016-07-25", "Holiday", "Local", "Guayaquil", "Fundacion de Guayaquil", "False"),
        ("2016-12-24", "Additional", "National", "Ecuador", "Navidad-1", "False"),
        ("2017-01-01", "Holiday", "National", "Ecuador", "Primer dia del ano", "True"),
        ("2017-01-02", "Transfer", "National", "Ecuador", "Traslado Primer dia del ano", "False"),
        ("2017-05-14", "Event", "National", "Ecuador", "Dia de la Madre", "False"),
        ("2017-08-10", "Holiday", "National", "Ecuador", "Primer Grito de Independencia", "False"),
        ("2017-08-11", "Transfer", "National", "Ecuador", "Traslado Primer Grito", "False"),
        ("2017-12-25", "Holiday", "National", "Ecuador", "Navidad", "False"),  # future calendar
    ], columns=["date", "type", "locale", "locale_name", "description", "transferred"]).to_csv(out / "holidays_events.csv", index=False)
    tx = train.groupby(["date", "store_nbr"], as_index=False)["sales"].sum().rename(columns={"sales": "transactions"})
    tx["transactions"] = (tx["transactions"] / 10).astype(int)
    tx.to_csv(out / "transactions.csv", index=False)
    return out


@pytest.fixture(scope="session")
def synthetic_dir(tmp_path_factory) -> Path:
    return make_synthetic(tmp_path_factory.mktemp("data"))


@pytest.fixture(scope="session")
def raw(synthetic_dir):
    from ml import data

    return data.from_csv(synthetic_dir)


@pytest.fixture(scope="session")
def stub_artifact(synthetic_dir, tmp_path_factory):
    """Run ml.train on the synthetic data with a tiny model (20 trees)."""
    from ml import train as T

    saved = dict(T.PARAMS)
    T.PARAMS.update(n_estimators=20, min_child_samples=5)
    try:
        model_dir = tmp_path_factory.mktemp("artifacts")
        cfg = T.TrainConfig(source="csv", data_dir=synthetic_dir, weeks_val=6, early_stopping=10, model_dir=model_dir, register=False)
        result = T.train(cfg, say=lambda _: None)
    finally:
        T.PARAMS.clear()
        T.PARAMS.update(saved)
    from app.core import registry

    return registry.load_artifact(result["artifact_path"]), Path(result["artifact_path"])


@pytest.fixture()
def db(tmp_path, monkeypatch, synthetic_dir):
    """Fresh SQLite DB (migrated with Alembic) and cleared settings/engine caches."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("API_KEYS", "user:user-key,ml_engineer:ml-key")
    monkeypatch.setenv("MODEL_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("DEMO_MODE", "true")
    from app import config
    from app.db import session

    config.get_settings.cache_clear()
    session.get_engine.cache_clear()
    session._session_factory.cache_clear()

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    with session.get_engine().begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield session
    session.get_engine().dispose()
    config.get_settings.cache_clear()
    session.get_engine.cache_clear()
    session._session_factory.cache_clear()


@pytest.fixture()
def seeded(db, synthetic_dir, stub_artifact):
    """DB with the synthetic history up to a cutoff (4 weeks held out) and the stub champion."""
    from simulator import seed

    _, path = stub_artifact
    summary = seed.seed(synthetic_dir, holdout_weeks=4, do_reset=False, champion=path)
    from app.core.predictor import predictor

    predictor._cache.clear()
    return summary


@pytest.fixture()
def client(seeded):
    from app.core import hooks
    from app.main import create_app
    from fastapi.testclient import TestClient

    hooks.clear()
    with TestClient(create_app()) as c:
        yield c
    hooks.clear()


USER = {"X-API-Key": "user-key"}
ML = {"X-API-Key": "ml-key"}


def pytest_configure() -> None:
    os.environ.setdefault("LOG_LEVEL", "WARNING")
