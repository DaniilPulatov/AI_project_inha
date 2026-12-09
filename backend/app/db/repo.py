"""Data access helpers. Parameterised SQLAlchemy queries only.

Everything returns plain pandas DataFrames with the column names used by
app.core.features (date = week end for weekly tables).
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, Integer, cast, func, select, tuple_
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.core import features as F
from app.db import models as m

CHUNK = 5000


# --------------------------------------------------------------------------- generic upsert
def upsert(session: Session, model: type[m.Base], rows: Sequence[dict], conflict_cols: Sequence[str]) -> int:
    """INSERT ... ON CONFLICT (conflict_cols) DO UPDATE for every non-key column."""
    if not rows:
        return 0
    dialect = session.get_bind().dialect.name
    insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
    table = model.__table__
    for i in range(0, len(rows), CHUNK):
        stmt = insert(table).values(list(rows[i : i + CHUNK]))
        update_cols = {c.name: stmt.excluded[c.name] for c in table.columns if c.name not in conflict_cols and c.name in rows[0]}
        stmt = stmt.on_conflict_do_update(index_elements=list(conflict_cols), set_=update_cols) if update_cols else stmt.on_conflict_do_nothing()
        session.execute(stmt)
    return len(rows)


def df_records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> list of dicts with python types (NaN -> None, Timestamp -> date)."""
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.date
    out = out.astype(object).where(out.notna(), None)
    return out.to_dict("records")


# --------------------------------------------------------------------------- raw tables
def load_stores(session: Session) -> pd.DataFrame:
    return pd.read_sql(select(m.Store), session.connection())


def load_holidays(session: Session) -> pd.DataFrame:
    df = pd.read_sql(select(m.Holiday), session.connection())
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_oil(session: Session) -> pd.DataFrame:
    df = pd.read_sql(select(m.OilPrice.date, m.OilPrice.price), session.connection())
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_sales_daily(engine: Engine, start: date | None = None, end: date | None = None) -> pd.DataFrame:
    """All raw daily sales (about 3M rows). Uses COPY on PostgreSQL because it is ~10x
    faster than row fetching."""
    if engine.dialect.name == "postgresql":
        cond = []
        if start:
            cond.append(f"date >= '{pd.Timestamp(start).date()}'")  # dates are formatted by pandas, not user text
        if end:
            cond.append(f"date <= '{pd.Timestamp(end).date()}'")
        where = f"WHERE {' AND '.join(cond)}" if cond else ""
        sql = f"COPY (SELECT date, store_nbr, family, sales, onpromotion FROM sales_daily {where}) TO STDOUT WITH CSV HEADER"
        buf = io.BytesIO()
        raw = engine.raw_connection()
        try:
            with raw.cursor() as cur, cur.copy(sql) as copy:
                for chunk in copy:
                    buf.write(chunk)
        finally:
            raw.close()
        buf.seek(0)
        df = pd.read_csv(buf, parse_dates=["date"])
    else:
        q = select(m.SalesDaily.date, m.SalesDaily.store_nbr, m.SalesDaily.family, m.SalesDaily.sales, m.SalesDaily.onpromotion)
        if start:
            q = q.where(m.SalesDaily.date >= start)
        if end:
            q = q.where(m.SalesDaily.date <= end)
        with engine.connect() as conn:
            df = pd.read_sql(q, conn)
        df["date"] = pd.to_datetime(df["date"])
    return df


# --------------------------------------------------------------------------- weekly table
def refresh_weekly_sales(session: Session, week_ends: Iterable[date]) -> int:
    """Re-aggregate weekly_sales from sales_daily for the given weeks (idempotent).
    Aggregation logic lives in core.features.aggregate_daily."""
    weeks = sorted({pd.Timestamp(w).date() for w in week_ends})
    if not weeks:
        return 0
    start = pd.Timestamp(weeks[0]) - pd.Timedelta(days=6)
    daily = pd.read_sql(
        select(m.SalesDaily.date, m.SalesDaily.store_nbr, m.SalesDaily.family, m.SalesDaily.sales, m.SalesDaily.onpromotion).where(
            m.SalesDaily.date >= start.date(), m.SalesDaily.date <= weeks[-1]
        ),
        session.connection(),
    )
    if daily.empty:
        return 0
    wk = F.aggregate_daily(daily)
    wk = wk[wk["date"].dt.date.isin(weeks)]
    return write_weekly(session, wk)


def write_weekly(session: Session, wk: pd.DataFrame) -> int:
    wk = wk.copy()
    wk["is_complete"] = wk["n_days"] >= F.expected_days(wk["date"])
    wk = wk.rename(columns={"date": "week_end"})[["store_nbr", "family", "week_end", "sales", "onpromotion", "n_days", "is_complete"]]
    return upsert(session, m.WeeklySales, df_records(wk), ["store_nbr", "family", "week_end"])


def load_weekly(
    session: Session, start: date | None = None, end: date | None = None, series: pd.DataFrame | None = None
) -> pd.DataFrame:
    """weekly_sales rows as a DataFrame (date = week end)."""
    q = select(
        m.WeeklySales.store_nbr, m.WeeklySales.family, m.WeeklySales.week_end, m.WeeklySales.sales,
        m.WeeklySales.onpromotion, m.WeeklySales.n_days, m.WeeklySales.is_complete,
    )
    if start:
        q = q.where(m.WeeklySales.week_end >= start)
    if end:
        q = q.where(m.WeeklySales.week_end <= end)
    if series is not None and len(series) < 200:  # small sets: filter in SQL, else in pandas
        keys = [(int(s), str(f)) for s, f in series[F.KEY].itertuples(index=False)]
        q = q.where(tuple_(m.WeeklySales.store_nbr, m.WeeklySales.family).in_(keys))
    df = pd.read_sql(q, session.connection()).rename(columns={"week_end": "date"})
    df["date"] = pd.to_datetime(df["date"])
    if series is not None and len(series) >= 200:
        df = df.merge(series[F.KEY].astype({"store_nbr": int, "family": str}), on=F.KEY)
    return df


def all_series(session: Session) -> pd.DataFrame:
    q = select(m.WeeklySales.store_nbr, m.WeeklySales.family).distinct()
    return pd.read_sql(q, session.connection()).sort_values(F.KEY).reset_index(drop=True)


def store_open(session: Session) -> pd.Series:
    """First week with sales > 0 per store; drives series_age (same as training)."""
    q = select(m.WeeklySales.store_nbr, func.min(m.WeeklySales.week_end)).where(m.WeeklySales.sales > 0).group_by(m.WeeklySales.store_nbr)
    rows = session.execute(q).all()
    return pd.Series({s: pd.Timestamp(d) for s, d in rows}, dtype="datetime64[ns]")


def latest_complete_week(session: Session) -> date | None:
    """Newest week in which at least 90% of series have complete data."""
    q = (
        select(m.WeeklySales.week_end)
        .group_by(m.WeeklySales.week_end)
        .having(func.sum(cast(m.WeeklySales.is_complete, Integer)) >= 0.9 * func.count())
        .order_by(m.WeeklySales.week_end.desc())
        .limit(1)
    )
    return session.execute(q).scalar()


def latest_week(session: Session) -> date | None:
    return session.execute(select(func.max(m.WeeklySales.week_end)).where(m.WeeklySales.n_days > 0)).scalar()


# --------------------------------------------------------------------------- views / config
# Views for monitoring (applied by alembic revision 0002).
VIEWS_SQL = (Path(__file__).with_name("views.sql")).read_text()


def get_config(session: Session, key: str, default: dict) -> dict:
    row = session.get(m.AppConfig, key)
    return {**default, **(row.value if row else {})}


def set_config(session: Session, key: str, value: dict) -> None:
    upsert(session, m.AppConfig, [{"key": key, "value": value}], ["key"])
    session.commit()
