"""Raw data loading for training: from PostgreSQL (default) or straight from the Kaggle CSVs."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))  # make `app` importable when run as a script


@dataclass
class RawData:
    daily: pd.DataFrame  # date, store_nbr, family, sales, onpromotion
    holidays: pd.DataFrame
    oil: pd.DataFrame  # date, price
    stores: pd.DataFrame


def from_csv(data_dir: Path) -> RawData:
    daily = pd.read_csv(data_dir / "train.csv", parse_dates=["date"], usecols=["date", "store_nbr", "family", "sales", "onpromotion"])
    oil = pd.read_csv(data_dir / "oil.csv", parse_dates=["date"]).rename(columns={"dcoilwtico": "price"})
    holidays = pd.read_csv(data_dir / "holidays_events.csv", parse_dates=["date"])
    stores = pd.read_csv(data_dir / "stores.csv")
    return RawData(daily, holidays, oil, stores)


def from_db() -> RawData:
    from app.db import repo
    from app.db.session import get_engine, new_session

    with new_session() as s:
        holidays, oil, stores = repo.load_holidays(s), repo.load_oil(s), repo.load_stores(s)
    return RawData(repo.load_sales_daily(get_engine()), holidays, oil, stores)


def load(source: str, data_dir: Path | None = None) -> RawData:
    if source == "csv":
        return from_csv(data_dir or ROOT / "data")
    return from_db()
