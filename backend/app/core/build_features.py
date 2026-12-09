"""Rebuild weekly_sales and feature_store from the raw tables. Idempotent (upserts).

    python -m app.core.build_features --from 2013-01 --version v1
"""

from __future__ import annotations

import argparse
import logging
import time

import pandas as pd
from sqlalchemy.orm import Session

from app.core import features as F
from app.db import models as m
from app.db import repo
from app.db.session import get_engine, new_session

log = logging.getLogger(__name__)


def feature_records(feats: pd.DataFrame, version: str) -> list[dict]:
    """Model-input columns of each row as one JSON object (NaN -> null)."""
    cols = [c for c in F.feature_columns() if c not in F.CAT_COLS]
    vals = feats[cols].astype(float).round(6)
    vals = vals.astype(object).where(vals.notna(), None)
    return [
        {"store_nbr": int(s), "family": str(f), "week_end": d.date(), "feature_version": version, "features": dict(zip(cols, row))}
        for s, f, d, row in zip(feats["store_nbr"], feats["family"], feats["date"], vals.itertuples(index=False, name=None))
    ]


def write_feature_rows(session: Session, feats: pd.DataFrame, version: str = F.FEATURE_VERSION) -> int:
    return repo.upsert(session, m.FeatureStore, feature_records(feats, version), ["store_nbr", "family", "week_end", "feature_version"])


def refresh_weeks(session: Session, weeks: list, version: str = F.FEATURE_VERSION) -> int:
    """Recompute feature_store rows for the given week ends only (after ingestion).

    Loads HISTORY_WEEKS of weekly_sales before the earliest week so lags and rolling
    means are complete; the result equals a full rebuild for those weeks.
    """
    if not weeks:
        return 0
    wk = pd.to_datetime(pd.Series(weeks))
    start = wk.min() - pd.Timedelta(weeks=F.HISTORY_WEEKS)
    weekly = repo.load_weekly(session, start.date(), wk.max().date())
    if weekly.empty:
        return 0
    grid = F.complete_grid(weekly, series=repo.all_series(session), start=start, end=wk.max())
    feats = F.make_features(grid, repo.load_holidays(session), repo.load_oil(session), repo.load_stores(session),
                            store_open=repo.store_open(session))
    feats = feats[feats["series_age"].notna() & feats["date"].isin(wk)]
    return write_feature_rows(session, feats, version)


def rebuild(start: str | None = None, version: str = F.FEATURE_VERSION) -> dict:
    t0 = time.time()
    daily = repo.load_sales_daily(get_engine())
    weekly = F.aggregate_daily(daily)
    with new_session() as s:
        n_weekly = repo.write_weekly(s, weekly)
        s.commit()
        grid = F.complete_grid(weekly)
        feats = F.make_features(grid, repo.load_holidays(s), repo.load_oil(s), repo.load_stores(s))
        feats = feats[feats["series_age"].notna()]
        if start:
            feats = feats[feats["date"] >= pd.Timestamp(start)]
        n_feat = write_feature_rows(s, feats, version)
        s.commit()
    out = {"weekly_rows": n_weekly, "feature_rows": n_feat, "seconds": round(time.time() - t0, 1)}
    log.info("feature pipeline done %s", out)
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--from", dest="start", help="first week to materialise in feature_store, e.g. 2013-01")
    p.add_argument("--version", default=F.FEATURE_VERSION)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(rebuild(a.start, a.version))


if __name__ == "__main__":
    main()
