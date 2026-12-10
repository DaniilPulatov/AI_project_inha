"""Load the Kaggle CSVs into the database (raw layer), then build the feature store.

    python -m simulator.seed --reset                 # history up to the cutoff
    python -m simulator.seed --reset --holdout-weeks 0   # everything

The last --holdout-weeks complete weeks of sales are NOT loaded: simulate.py replays
them week by week. Holidays and oil are loaded in full (the calendar is known in
advance; oil is lagged by the features, so future prices are never used).

On PostgreSQL the raw tables are loaded with COPY into a staging table in 500k-row
chunks and upserted with ON CONFLICT; row counts are checked against the CSVs.
"""

from __future__ import annotations

import argparse
import io
import logging
import shutil
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import get_settings  # noqa: E402
from app.core import (
    build_features,  # noqa: E402
    registry,  # noqa: E402
    rewind,  # noqa: E402
)
from app.core import features as F  # noqa: E402
from app.db import repo  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.db.session import get_engine, new_session  # noqa: E402
from sqlalchemy import text  # noqa: E402

log = logging.getLogger("seed")
CHUNK_ROWS = 500_000

# table -> (columns in CSV order, conflict key)
TABLES = {
    "stores": (["store_nbr", "city", "state", "type", "cluster"], ["store_nbr"]),
    "holidays": (["date", "type", "locale", "locale_name", "description", "transferred"], ["date", "type", "locale", "locale_name", "description"]),
    "oil_prices": (["date", "price"], ["date"]),
    "transactions": (["date", "store_nbr", "transactions"], ["date", "store_nbr"]),
    "sales_daily": (["date", "store_nbr", "family", "sales", "onpromotion"], ["store_nbr", "family", "date"]),
}


CSV_FILES = ["train.csv", "stores.csv", "oil.csv", "holidays_events.csv", "transactions.csv"]


def read_csvs(data_dir: Path) -> dict[str, pd.DataFrame]:
    missing = [f for f in CSV_FILES if not (data_dir / f).is_file()]
    if missing:
        raise SystemExit(
            f"missing CSV files in {data_dir}: {', '.join(missing)}\n"
            "Download them from https://www.kaggle.com/competitions/store-sales-time-series-forecasting/data\n"
            "(e.g. `kaggle competitions download -c store-sales-time-series-forecasting`) and unzip into data/."
        )
    stores = pd.read_csv(data_dir / "stores.csv")
    hol = pd.read_csv(data_dir / "holidays_events.csv")
    hol["transferred"] = hol["transferred"].astype(str).str.lower() == "true"
    oil = pd.read_csv(data_dir / "oil.csv").rename(columns={"dcoilwtico": "price"}).dropna(subset=["price"])
    tx = pd.read_csv(data_dir / "transactions.csv")
    sales = pd.read_csv(data_dir / "train.csv", usecols=["date", "store_nbr", "family", "sales", "onpromotion"])
    return {"stores": stores, "holidays": hol, "oil_prices": oil, "transactions": tx, "sales_daily": sales}


def cutoff_date(sales: pd.DataFrame, holdout_weeks: int) -> pd.Timestamp | None:
    """Last day to load: end of the week `holdout_weeks` complete weeks before the end."""
    if holdout_weeks <= 0:
        return None
    last = pd.to_datetime(sales["date"]).max()
    last_full_week = F.week_end(pd.Series([last]))[0]
    if last_full_week != last:  # data ends mid-week: that partial week is held out too
        last_full_week -= pd.Timedelta(weeks=1)
    return last_full_week - pd.Timedelta(weeks=holdout_weeks)


def copy_upsert(engine, table: str, df: pd.DataFrame, cols: list[str], key: list[str]) -> None:
    """PostgreSQL: COPY chunks into a temp staging table, then INSERT .. ON CONFLICT."""
    updates = [c for c in cols if c not in key]
    set_sql = ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
    conflict = f"ON CONFLICT ({', '.join(key)}) DO " + (f"UPDATE SET {set_sql}" if updates else "NOTHING")
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            for start in range(0, len(df), CHUNK_ROWS):
                chunk = df.iloc[start:start + CHUNK_ROWS][cols]
                # stage holds only the CSV columns; other columns get the table's defaults on INSERT
                cur.execute(f"CREATE TEMP TABLE stage ON COMMIT DROP AS SELECT {', '.join(cols)} FROM {table} WITH NO DATA")
                buf = io.StringIO()
                chunk.to_csv(buf, index=False, header=False)
                buf.seek(0)
                with cur.copy(f"COPY stage ({', '.join(cols)}) FROM STDIN WITH CSV") as cp:
                    while data := buf.read(1 << 20):
                        cp.write(data)
                cur.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {', '.join(cols)} FROM stage {conflict}")
                raw.commit()
                log.info("  %s: %d / %d rows", table, min(start + CHUNK_ROWS, len(df)), len(df))
    finally:
        raw.close()


def load_table(engine, table: str, df: pd.DataFrame) -> None:
    cols, key = TABLES[table]
    if engine.dialect.name == "postgresql":
        copy_upsert(engine, table, df, cols, key)
    else:  # SQLite (tests): plain upsert through the ORM helper
        model = next(mp.class_ for mp in Base.registry.mappers if mp.class_.__tablename__ == table)
        with new_session() as s:
            part = df[cols].copy()
            if "date" in part:
                part["date"] = pd.to_datetime(part["date"])  # ORM path needs real dates
            repo.upsert(s, model, repo.df_records(part), key)
            s.commit()


def check_counts(engine, expected: dict[str, int]) -> None:
    with engine.connect() as conn:
        for table, n in expected.items():
            got = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()  # table names are constants
            status = "ok" if got == n else "MISMATCH"
            log.info("row count %-13s csv=%-9d db=%-9d %s", table, n, got, status)
            if got != n:
                raise SystemExit(f"row count mismatch for {table}: csv={n} db={got}")


def reset(engine) -> None:
    """Drop and recreate everything through Alembic (migrations from scratch)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")


def seed(data_dir: Path, holdout_weeks: int, do_reset: bool, champion: Path | None) -> dict:
    t0 = time.time()
    engine = get_engine()
    if do_reset:
        log.info("resetting database")
        reset(engine)
    frames = read_csvs(data_dir)
    cut = cutoff_date(frames["sales_daily"], holdout_weeks)
    if cut is not None:
        sales = frames["sales_daily"]
        frames["sales_daily"] = sales[pd.to_datetime(sales["date"]) <= cut]
        tx = frames["transactions"]
        frames["transactions"] = tx[pd.to_datetime(tx["date"]) <= cut]
        log.info("cutoff %s: holding out %d weeks for the simulator", cut.date(), holdout_weeks)

    for table in TABLES:  # stores first: order matters only for readability
        log.info("loading %s (%d rows)", table, len(frames[table]))
        load_table(engine, table, frames[table])
    check_counts(engine, {t: len(df) for t, df in frames.items()})

    log.info("building weekly_sales and feature_store")
    stats = build_features.rebuild()
    with new_session() as s:  # where "Reset to start" in the simulator rewinds to
        repo.set_config(s, rewind.CUTOFF_KEY, {"week": str(cut.date()) if cut is not None else None})
    if champion is not None:
        art = registry.load_artifact(champion.resolve())
        target = get_settings().model_dir / art["version"]
        if champion.resolve().parent != target.resolve():  # artifact lives elsewhere: copy it into MODEL_DIR
            shutil.copytree(champion.resolve().parent, target, dirs_exist_ok=True)
        with new_session() as s:
            registry.register(s, art, champion, status="champion")
        log.info("registered %s as champion", art["version"])
    summary = {"cutoff": str(cut.date()) if cut is not None else None, **stats, "seconds": round(time.time() - t0, 1)}
    log.info("done: %s", summary)
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", type=Path, default=ROOT / "data")
    p.add_argument("--holdout-weeks", type=int, default=16, help="last complete weeks kept back for simulate.py (0 = load all)")
    p.add_argument("--reset", action="store_true", help="drop all tables and re-run migrations first")
    p.add_argument("--champion", type=Path, help="artifact file (model.joblib) to register as champion")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    seed(a.data_dir, a.holdout_weeks, a.reset, a.champion)


if __name__ == "__main__":
    main()
