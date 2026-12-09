"""Weekly feature engineering: the ONLY place where model features are computed.

Training (ml/train.py), the API (core/predictor.py), the feature-store CLI and the
simulator all call these functions, so training and serving cannot drift apart.

The logic comes from the project notebook (INHA_AI_project.ipynb). Changes vs. the
notebook, each needed to make the features reproducible from a short history window
or to remove leakage, are marked with "CHANGED vs notebook":

1. Holiday neighbour weeks are read from the calendar, not by shifting rows. A row
   shift needs the row of the NEXT week, which does not exist at forecast time.
2. series_age = weeks since the store first sold anything (notebook: cumcount after an
   inner merge with transactions, i.e. weeks since the store started trading). A
   cumcount depends on where the data window starts; a date difference does not.
3. Transactions are not a feature. The notebook merged the SAME week's transactions
   (unknown at forecast time = leakage) with an inner join that silently dropped rows.
4. Rolling means use groupby().rolling() instead of transform(lambda): same numbers,
   much faster.

Conventions
-----------
* Series key = (store_nbr, family). Weeks end on Sunday (pandas resample 'W').
* A row is the week being predicted ("Setup B"): every feature built from sales
  history is shifted by at least H weeks. Calendar facts may look forward.
* Model target: target_log = log1p(weekly sales).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

KEY: list[str] = ["store_nbr", "family"]
CAT_COLS: list[str] = ["store_nbr", "family"]

FEATURE_VERSION = "v1"  # bump whenever feature logic changes
LAGS: tuple[int, ...] = (1, 2, 3, 4, 8, 13, 26, 52)
WINDOWS: tuple[int, ...] = (4, 13, 26, 52)
OIL_ROLL_WINDOWS: tuple[int, ...] = (4, 8)
# Weeks of history the predictor loads before the target week. Must cover the
# longest lag / rolling window (52) plus the horizon.
HISTORY_WEEKS = 60

HOLIDAY_FLAGS = ["is_holiday", "is_event", "is_additional", "is_work_day"]
HOLIDAY_COLS = [c + "_days" for c in HOLIDAY_FLAGS + ["is_weekday_holiday"]] + [
    "has_holiday",
    "has_event",
    "holiday_prev_week",
    "holiday_next_week",
]
OIL_BASE_COLS = ["oil_mean", "oil_last", "oil_min", "oil_max", "oil_std", "oil_change", "oil_pct_change"]


# --------------------------------------------------------------------------- helpers
def week_end(dates: pd.Series) -> pd.Series:
    """Map each date to the Sunday that closes its week (same bins as resample('W'))."""
    dates = pd.to_datetime(dates)
    return dates + pd.to_timedelta((6 - dates.dt.day_of_week) % 7, unit="D")


def expected_days(week_ends: pd.Series) -> pd.Series:
    """Number of days a complete week has. Favorita stores close on 25 December,
    so the raw data never has that day: such a week is complete with 6 days."""
    we = pd.to_datetime(week_ends)
    christmas = pd.to_datetime(we.dt.year.astype(str) + "-12-25")
    has_xmas = (christmas <= we) & (christmas > we - pd.Timedelta(days=7))
    return 7 - has_xmas.astype(int)


def feature_columns(H: int = 1) -> list[str]:
    """Model input columns in the exact order used for training."""
    lags = [f"sales_lag_{lag}" for lag in LAGS if lag >= H]
    rolls = [f"sales_roll{w}_mean" for w in WINDOWS]
    oil_cols = OIL_BASE_COLS + [f"oil_roll{r}_mean" for r in OIL_ROLL_WINDOWS] + ["oil_trend"]
    oil = [f"{c}_lag{H}" for c in oil_cols]
    return [*CAT_COLS, "onpromotion", *lags, *rolls, *HOLIDAY_COLS, *oil, "week_of_year", "month", "series_age"]


# --------------------------------------------------------------------------- daily -> weekly
def aggregate_daily(daily: pd.DataFrame) -> pd.DataFrame:
    """Sum raw daily rows into weekly rows (only weeks that have rows).

    daily : columns date, store_nbr, family, sales (NaN allowed = planned promotion
            row without actuals yet), onpromotion.
    Returns store_nbr, family, date (week end), sales, onpromotion, n_days where
    n_days = days that really had sales values.
    """
    d = daily[["date", *KEY, "sales", "onpromotion"]].copy()
    d["date"] = pd.to_datetime(d["date"])
    d["week_end"] = week_end(d["date"])
    d["has_sales"] = d["sales"].notna().astype(int)
    d[["sales", "onpromotion"]] = d[["sales", "onpromotion"]].fillna(0)
    wk = d.groupby([*KEY, "week_end"], observed=True).agg(
        sales=("sales", "sum"), onpromotion=("onpromotion", "sum"), n_days=("has_sales", "sum")
    )
    return wk.reset_index().rename(columns={"week_end": "date"})


def complete_grid(
    weekly: pd.DataFrame,
    series: pd.DataFrame | None = None,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Make the weekly table regular: every series gets every week in [start, end].

    Like the notebook's restore_dates(): missing weeks count as 0 sales (n_days = 0).
    series : key columns to include (default: the series present in `weekly`).
    Adds is_complete = the week has all its days (Christmas weeks have 6).
    """
    weekly = weekly.copy()
    weekly["date"] = pd.to_datetime(weekly["date"])
    if series is None:
        series = weekly[KEY].drop_duplicates()
    first = weekly["date"].min() if start is None else pd.Timestamp(start)
    last = weekly["date"].max() if end is None else max(weekly["date"].max(), pd.Timestamp(end))
    weeks = pd.date_range(first, last, freq="W")
    grid = pd.MultiIndex.from_frame(series[KEY].drop_duplicates().merge(pd.DataFrame({"date": weeks}), how="cross"))
    cols = ["sales", "onpromotion", "n_days"]
    wk = weekly.set_index([*KEY, "date"])[cols].reindex(grid).fillna(0).reset_index()
    wk["n_days"] = wk["n_days"].astype(int)
    wk["is_complete"] = wk["n_days"] >= expected_days(wk["date"])
    return wk.sort_values([*KEY, "date"]).reset_index(drop=True)


def weekly_from_daily(daily: pd.DataFrame, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Raw daily rows -> regular weekly grid (aggregate_daily + complete_grid)."""
    return complete_grid(aggregate_daily(daily), end=end)


def store_open_weeks(weekly: pd.DataFrame) -> pd.Series:
    """First week with any sales per store (store_nbr -> week end)."""
    sold = weekly[weekly["sales"] > 0]
    return sold.groupby("store_nbr")["date"].min()


# --------------------------------------------------------------------------- feature blocks
def add_lag_feats(weekly: pd.DataFrame, H: int = 1) -> pd.DataFrame:
    """Lags and rolling means of target_log, always inside the series and shifted by H."""
    df = weekly.sort_values([*KEY, "date"]).reset_index(drop=True)
    grp = df.groupby(KEY, observed=True, sort=False)["target_log"]
    for lag in LAGS:
        if lag >= H:
            df[f"sales_lag_{lag}"] = grp.shift(lag)
    shifted = grp.shift(H)  # shift BEFORE rolling: no leakage
    shifted_grp = shifted.groupby([df[k] for k in KEY], observed=True, sort=False)
    for win in WINDOWS:
        rolled = shifted_grp.rolling(win, min_periods=1).mean().reset_index(level=list(range(len(KEY))), drop=True)
        df[f"sales_roll{win}_mean"] = rolled.sort_index().astype("float32")
    return df


def _weekly_holidays(holidays: pd.DataFrame, stores: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Holiday day-counts per (store_nbr, week end) for all weeks in [start, end]."""
    hol = holidays.copy()
    hol["date"] = pd.to_datetime(hol["date"])
    hol = hol[hol["transferred"].astype(str).str.lower() != "true"]  # drop moved holidays

    hol["is_holiday"] = hol["type"].isin(["Holiday", "Transfer", "Bridge"]).astype(int)
    hol["is_event"] = (hol["type"] == "Event").astype(int)
    hol["is_additional"] = (hol["type"] == "Additional").astype(int)
    hol["is_work_day"] = (hol["type"] == "Work Day").astype(int)

    all_days = pd.date_range(start - pd.Timedelta(days=6), end, freq="D")
    base = pd.MultiIndex.from_product([stores["store_nbr"].unique(), all_days], names=["store_nbr", "date"]).to_frame(index=False)
    base = base.merge(stores[["store_nbr", "city", "state"]], on="store_nbr", how="left")

    parts = []
    nat = hol[hol["locale"] == "National"].groupby("date")[HOLIDAY_FLAGS].max().reset_index()
    parts.append(base[["store_nbr", "date"]].merge(nat, on="date", how="inner"))

    reg = hol[hol["locale"] == "Regional"].rename(columns={"locale_name": "state"})
    reg = reg.groupby(["date", "state"])[HOLIDAY_FLAGS].max().reset_index()
    parts.append(base[["store_nbr", "date", "state"]].merge(reg, on=["date", "state"], how="inner").drop(columns="state"))

    loc = hol[hol["locale"] == "Local"].rename(columns={"locale_name": "city"})
    loc = loc.groupby(["date", "city"])[HOLIDAY_FLAGS].max().reset_index()
    parts.append(base[["store_nbr", "date", "city"]].merge(loc, on=["date", "city"], how="inner").drop(columns="city"))

    daily = pd.concat(parts, ignore_index=True).groupby(["store_nbr", "date"])[HOLIDAY_FLAGS].max().reset_index()
    daily["week"] = week_end(daily["date"])
    daily["is_weekday_holiday"] = ((daily["is_holiday"] == 1) & (daily["date"].dt.day_of_week < 5)).astype(int)

    agg_cols = HOLIDAY_FLAGS + ["is_weekday_holiday"]
    wk = (
        daily.groupby(["store_nbr", "week"])[agg_cols]
        .sum()
        .reset_index()
        .rename(columns={"week": "date", **{c: c + "_days" for c in agg_cols}})
    )
    # full store x week grid so neighbour lookups find zeros instead of gaps
    weeks = pd.date_range(week_end(pd.Series([start]))[0], end, freq="W")
    grid = pd.MultiIndex.from_product([stores["store_nbr"].unique(), weeks], names=["store_nbr", "date"])
    return wk.set_index(["store_nbr", "date"]).reindex(grid, fill_value=0).reset_index()


def prepare_holidays(weekly: pd.DataFrame, holidays: pd.DataFrame, stores: pd.DataFrame) -> pd.DataFrame:
    """Add weekly holiday counts; local/regional holidays matched to each store's city/state."""
    weekly = weekly.copy()
    weekly["date"] = pd.to_datetime(weekly["date"])
    start = weekly["date"].min() - pd.Timedelta(weeks=1)
    end = weekly["date"].max() + pd.Timedelta(weeks=1)
    wk = _weekly_holidays(holidays, stores, start, end)

    day_cols = [c for c in HOLIDAY_COLS if c.endswith("_days")]
    n_before = len(weekly)
    weekly = weekly.merge(wk, on=["store_nbr", "date"], how="left", validate="m:1")
    assert len(weekly) == n_before, "row count changed: duplicate keys in holiday table"
    weekly[day_cols] = weekly[day_cols].fillna(0)
    weekly["has_holiday"] = (weekly["is_holiday_days"] > 0).astype(int)
    weekly["has_event"] = (weekly["is_event_days"] > 0).astype(int)

    # CHANGED vs notebook: neighbour weeks come from the calendar (known in advance).
    nb = wk[["store_nbr", "date", "is_holiday_days"]]
    prev = nb.assign(date=nb["date"] + pd.Timedelta(weeks=1)).rename(columns={"is_holiday_days": "holiday_prev_week"})
    nxt = nb.assign(date=nb["date"] - pd.Timedelta(weeks=1)).rename(columns={"is_holiday_days": "holiday_next_week"})
    weekly = weekly.merge(prev, on=["store_nbr", "date"], how="left").merge(nxt, on=["store_nbr", "date"], how="left")
    weekly[["holiday_prev_week", "holiday_next_week"]] = weekly[["holiday_prev_week", "holiday_next_week"]].astype(float)
    return weekly


def prepare_oil(weekly: pd.DataFrame, oil: pd.DataFrame, price_col: str = "price", lag_weeks: int = 1) -> pd.DataFrame:
    """Add lagged weekly oil features. Forward-fill only; weeks after the last known
    price stay NaN (never back-filled over the forecast period)."""
    weekly = weekly.copy()
    weekly["date"] = pd.to_datetime(weekly["date"])

    o = oil[["date", price_col]].copy()
    o["date"] = pd.to_datetime(o["date"])
    o = o.drop_duplicates("date").set_index("date")[price_col].sort_index().asfreq("D")
    o = o.ffill()  # carry the last known price forward

    w = o.resample("W")
    wk = pd.DataFrame({"oil_mean": w.mean(), "oil_last": w.last(), "oil_min": w.min(), "oil_max": w.max(), "oil_std": w.std()})
    wk["oil_change"] = wk["oil_last"] - wk["oil_last"].shift(1)
    wk["oil_pct_change"] = wk["oil_last"].pct_change(fill_method=None)
    for r in OIL_ROLL_WINDOWS:
        wk[f"oil_roll{r}_mean"] = wk["oil_mean"].rolling(r, min_periods=1).mean()
    short, long_ = min(OIL_ROLL_WINDOWS), max(OIL_ROLL_WINDOWS)
    wk["oil_trend"] = wk[f"oil_roll{short}_mean"] / wk[f"oil_roll{long_}_mean"] - 1

    full_idx = pd.date_range(wk.index.min(), max(wk.index.max(), weekly["date"].max()), freq="W")
    wk = wk.reindex(full_idx).shift(lag_weeks)  # row D = oil info known lag_weeks earlier
    wk.columns = [f"{c}_lag{lag_weeks}" for c in wk.columns]
    wk = wk.rename_axis("date").reset_index()

    n_before = len(weekly)
    weekly = weekly.merge(wk, on="date", how="left", validate="m:1")
    assert len(weekly) == n_before, "row count changed: duplicate dates"
    return weekly


# --------------------------------------------------------------------------- main entry
def make_features(
    weekly: pd.DataFrame,
    holidays: pd.DataFrame,
    oil: pd.DataFrame,
    stores: pd.DataFrame,
    store_open: pd.Series | None = None,
    H: int = 1,
) -> pd.DataFrame:
    """Build the model table from a regular weekly grid (output of weekly_from_daily).

    Pure function, no DB access. Returns the input columns plus target_log and every
    column of feature_columns(H). Rows before the store opened get series_age = NaN;
    training drops them (the notebook dropped them via the transactions inner join).
    """
    df = weekly.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["target_log"] = np.log1p(df["sales"])

    df = add_lag_feats(df, H)
    df = prepare_holidays(df, holidays, stores)
    df = prepare_oil(df, oil, lag_weeks=H)
    df["week_of_year"] = df["date"].dt.isocalendar().week.astype(int)
    df["month"] = df["date"].dt.month

    if store_open is None:
        store_open = store_open_weeks(weekly)
    opened = pd.to_datetime(df["store_nbr"].map(store_open))
    age = (df["date"] - opened).dt.days // 7
    df["series_age"] = age.where(age >= 0)
    return df.sort_values([*KEY, "date"]).reset_index(drop=True)


def set_categories(df: pd.DataFrame, categories: dict[str, list]) -> pd.DataFrame:
    """Use the category levels saved with the model, never levels from the current batch."""
    df = df.copy()
    for col in CAT_COLS:
        df[col] = pd.Categorical(df[col], categories=categories[col])
    return df


def build_training_table(
    daily: pd.DataFrame, holidays: pd.DataFrame, oil: pd.DataFrame, stores: pd.DataFrame, H: int = 1
) -> pd.DataFrame:
    """Daily raw data -> feature table with one row per series-week usable for training.

    Drops rows before the store opened and incomplete target weeks (n_days below the
    expected count, e.g. the partial last week of the data).
    """
    weekly = weekly_from_daily(daily)
    df = make_features(weekly, holidays, oil, stores, H=H)
    keep = df["series_age"].notna() & df["is_complete"]
    return df[keep].reset_index(drop=True)
