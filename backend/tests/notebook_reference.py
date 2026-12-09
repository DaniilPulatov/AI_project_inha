"""Verbatim copy of the notebook feature code (INHA_AI_project.ipynb).

Used ONLY by tests, to prove app/core/features.py keeps the notebook's behaviour
for the columns that were not deliberately changed. Do not import from app code.
"""

import numpy as np
import pandas as pd

key = ["store_nbr", "family"]


def restore_dates(train: pd.DataFrame) -> pd.DataFrame:
    full_dates = pd.date_range(train.date.min(), train.date.max(), freq="D")
    grid = pd.MultiIndex.from_product(
        [train["store_nbr"].unique(), train["family"].unique(), full_dates], names=key + ["date"]
    )
    train = train.set_index(key + ["date"]).reindex(grid).reset_index()
    return train


def add_lag_feats(train: pd.DataFrame, lags=(1, 7, 14, 21, 30), windows=(7, 14)):
    df = train.copy()
    df = df.sort_values(key + ["date"]).reset_index(drop=True)
    grp = df.groupby(key, observed=True)["target_log"]
    for lag in lags:
        df[f"sales_lag_{lag}"] = grp.shift(lag)
    for win in windows:
        df[f"sales_roll{win}_mean"] = grp.transform(lambda s: s.shift(1).rolling(win, min_periods=1).mean()).astype("float32")
    return df


def prepare_holidays(weekly, holidays_df, stores=None, key=("store_nbr", "family"), add_neighbors=True):
    key = list(key)
    weekly = weekly.copy()
    weekly["date"] = pd.to_datetime(weekly["date"])
    hol = holidays_df.copy()
    hol["date"] = pd.to_datetime(hol["date"])
    hol = hol[hol["transferred"].astype(str).str.lower() != "true"]
    hol["is_holiday"] = hol["type"].isin(["Holiday", "Transfer", "Bridge"]).astype(int)
    hol["is_event"] = (hol["type"] == "Event").astype(int)
    hol["is_additional"] = (hol["type"] == "Additional").astype(int)
    hol["is_work_day"] = (hol["type"] == "Work Day").astype(int)
    flag_cols = ["is_holiday", "is_event", "is_additional", "is_work_day"]
    all_days = pd.date_range(weekly["date"].min() - pd.Timedelta(days=6), weekly["date"].max(), freq="D")
    store_ids = stores["store_nbr"].unique()
    base = pd.MultiIndex.from_product([store_ids, all_days], names=["store_nbr", "date"]).to_frame(index=False)
    base = base.merge(stores[["store_nbr", "city", "state"]], on="store_nbr", how="left")
    parts = []
    nat = hol[hol["locale"] == "National"].groupby("date")[flag_cols].max().reset_index()
    parts.append(base[["store_nbr", "date"]].merge(nat, on="date", how="inner"))
    reg = hol[hol["locale"] == "Regional"].rename(columns={"locale_name": "state"})
    reg = reg.groupby(["date", "state"])[flag_cols].max().reset_index()
    parts.append(base[["store_nbr", "date", "state"]].merge(reg, on=["date", "state"], how="inner").drop(columns="state"))
    loc = hol[hol["locale"] == "Local"].rename(columns={"locale_name": "city"})
    loc = loc.groupby(["date", "city"])[flag_cols].max().reset_index()
    parts.append(base[["store_nbr", "date", "city"]].merge(loc, on=["date", "city"], how="inner").drop(columns="city"))
    daily = pd.concat(parts, ignore_index=True).groupby(["store_nbr", "date"])[flag_cols].max().reset_index()
    group_keys = ["store_nbr"]
    daily["week"] = daily["date"] + pd.to_timedelta((6 - daily["date"].dt.day_of_week) % 7, unit="D")
    daily["is_weekday_holiday"] = ((daily["is_holiday"] == 1) & (daily["date"].dt.day_of_week < 5)).astype(int)
    agg_cols = flag_cols + ["is_weekday_holiday"]
    wk = (
        daily.groupby(group_keys + ["week"])[agg_cols]
        .sum()
        .reset_index()
        .rename(columns={"week": "date", **{c: c + "_days" for c in agg_cols}})
    )
    hol_cols = [c + "_days" for c in agg_cols]
    weekly = weekly.merge(wk, on=group_keys + ["date"], how="left", validate="m:1")
    weekly[hol_cols] = weekly[hol_cols].fillna(0)
    weekly["has_holiday"] = (weekly["is_holiday_days"] > 0).astype(int)
    weekly["has_event"] = (weekly["is_event_days"] > 0).astype(int)
    if add_neighbors:
        weekly = weekly.sort_values(key + ["date"])
        g = weekly.groupby(key)["is_holiday_days"]
        weekly["holiday_prev_week"] = g.shift(1)
        weekly["holiday_next_week"] = g.shift(-1)
    return weekly.reset_index(drop=True)


def prepare_oil(weekly, oil_df, price_col="dcoilwtico", lag_weeks=1, roll_windows=(4, 8), fill_leading=False):
    weekly = weekly.copy()
    weekly["date"] = pd.to_datetime(weekly["date"])
    oil = oil_df[["date", price_col]].copy()
    oil["date"] = pd.to_datetime(oil["date"])
    oil = oil.drop_duplicates("date").set_index("date")[price_col].sort_index().asfreq("D")
    oil = oil.ffill()
    if fill_leading:
        oil = oil.bfill()
    w = oil.resample("W")
    wk = pd.DataFrame({"oil_mean": w.mean(), "oil_last": w.last(), "oil_min": w.min(), "oil_max": w.max(), "oil_std": w.std()})
    wk["oil_change"] = wk["oil_last"] - wk["oil_last"].shift(1)
    wk["oil_pct_change"] = wk["oil_last"].pct_change(fill_method=None)
    for r in roll_windows:
        wk[f"oil_roll{r}_mean"] = wk["oil_mean"].rolling(r, min_periods=1).mean()
    if len(roll_windows) >= 2:
        short, long_ = min(roll_windows), max(roll_windows)
        wk["oil_trend"] = wk[f"oil_roll{short}_mean"] / wk[f"oil_roll{long_}_mean"] - 1
    full_idx = pd.date_range(wk.index.min(), max(wk.index.max(), weekly["date"].max()), freq="W")
    wk = wk.reindex(full_idx)
    wk = wk.shift(lag_weeks)
    wk.columns = [f"{c}_lag{lag_weeks}" for c in wk.columns]
    wk = wk.rename_axis("date").reset_index()
    weekly = weekly.merge(wk, on="date", how="left", validate="m:1")
    return weekly


def prepare_weekly_set(train, hdays, stores, oil, lags=(1, 2, 3, 4, 8, 13, 26, 52), windows=(4, 13, 26, 52)):
    """Notebook pipeline WITHOUT the (leaky) transactions merge."""
    df = train.copy()
    df = restore_dates(df).fillna(0)
    weekly = (df.groupby(key)).resample("W", on="date")[["sales", "onpromotion"]].sum().reset_index()
    weekly["target_log"] = np.log1p(weekly["sales"])
    weekly_lag = add_lag_feats(weekly, lags, windows)
    weekly_hol = prepare_holidays(weekly_lag, hdays, stores)
    weekly_hol_oil = prepare_oil(weekly_hol, oil, lag_weeks=1)
    weekly_hol_oil["week_of_year"] = weekly_hol_oil["date"].dt.isocalendar().week.astype(int)
    weekly_hol_oil["month"] = weekly_hol_oil["date"].dt.month
    return weekly_hol_oil
