"""Replay held-out weeks against the running API so time seems to pass.

For each simulated week t (the last loaded complete week is the first origin):
  1. POST /sales with the PLANNED promotions of week t+1 (sales = null),
  2. POST /forecast for t+1 with origin t,
  3. wait --speed seconds (0 = instant),
  4. POST /sales with the true daily rows of t+1 (actuals arrive; the API's
     after_ingest hook refreshes features, recomputes metrics and evaluates alerts),
  5. wait until that hook has written the metrics of t+1 (it runs after the /sales
     response, so reading them right away would see the previous week),
  6. repeat.

Each run continues from the newest complete week in the DB. When all held-out weeks
are used up, rewind first: "Reset to start" in the ML Console or --rewind here.

Faults from scenarios.yaml are applied to the actuals before they are sent.

    python -m simulator.simulate --scenario level_shift --weeks 8 --speed 0
    python -m simulator.simulate --live 10        # one simulated week every 10 s
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core import features as F  # noqa: E402  (week_end helper only; no feature logic here)

log = logging.getLogger("simulate")
POST_CHUNK = 20_000  # rows per ingestion request (API limit is MAX_ROWS)


# --------------------------------------------------------------------------- scenarios
def load_scenario(name: str, overrides: dict | None = None) -> dict:
    with open(ROOT / "simulator" / "scenarios.yaml") as f:
        all_s = yaml.safe_load(f)
    if name not in all_s:
        raise SystemExit(f"unknown scenario {name!r}; choose from {sorted(all_s)}")
    sc = dict(all_s[name] or {})
    sc.update({k: v for k, v in (overrides or {}).items() if v is not None})
    sc["name"] = name
    sc["kind"] = name  # apply_faults switches on the scenario name
    return sc


def apply_faults(rows: pd.DataFrame, sc: dict, step: int, rng: np.random.Generator) -> pd.DataFrame:
    """Modify the TRUE daily rows of the target week according to the scenario.
    `step` = index of the simulated week (0-based); faults start at sc['start_week']."""
    kind = sc.get("kind", "normal")
    if step < sc.get("start_week", 0) or kind in ("normal", "late_actuals", "new_series", "holiday_shock"):
        return rows
    rows = rows.copy()
    if kind == "level_shift":
        rows["sales"] = rows["sales"] * sc.get("factor", 1.4)
    elif kind == "promo_surge":
        rows["onpromotion"] = (rows["onpromotion"] * sc.get("factor", 3)).round().astype(int)
    elif kind == "missing_data":
        stores = rng.choice(rows["store_nbr"].unique(), size=sc.get("n_stores", 5), replace=False)
        drop = rows["store_nbr"].isin(stores)
        days = rows["date"].unique()
        drop_days = rng.choice(days, size=min(sc.get("n_days", 2), len(days)), replace=False)
        rows = rows[~(drop | rows["date"].isin(drop_days) & (rng.random(len(rows)) < 0.5))]
    return rows


# --------------------------------------------------------------------------- client
@dataclass
class Api:
    base: str
    key: str
    client: httpx.Client = field(init=False)

    def __post_init__(self) -> None:
        self.client = httpx.Client(base_url=self.base.rstrip("/") + "/api/v1", headers={"X-API-Key": self.key}, timeout=300)

    def post(self, path: str, body: dict | list, ok=(200,)) -> httpx.Response:
        r = self.client.post(path, json=body)
        if r.status_code not in ok:
            raise RuntimeError(f"POST {path} -> {r.status_code}: {r.text[:300]}")
        return r

    def get(self, path: str, **params):
        r = self.client.get(path, params=params)
        r.raise_for_status()
        return r.json()

    def send_sales(self, rows: pd.DataFrame) -> None:
        rows = rows.assign(date=rows["date"].dt.strftime("%Y-%m-%d"))
        rows = rows.astype(object).where(rows.notna(), None)
        recs = rows[["date", "store_nbr", "family", "sales", "onpromotion"]].to_dict("records")
        for i in range(0, len(recs), POST_CHUNK):
            self.post("/sales", {"rows": recs[i:i + POST_CHUNK]})


# --------------------------------------------------------------------------- loop
def wait_for_metrics(api: Api, week: pd.Timestamp, timeout: float = 300) -> list[dict]:
    """Poll until the after_ingest hook has stored the accuracy row of `week` ([] on timeout).
    It also refreshes the feature store, which the next week's forecast reads."""
    deadline = time.monotonic() + timeout
    while True:
        rows = api.get("/mlops/metrics/accuracy", scope="all", **{"from": str(week.date()), "to": str(week.date())})["rows"]
        if rows or time.monotonic() > deadline:
            if not rows:
                log.warning("week %s: no metrics after %.0f s", week.date(), timeout)
            return rows
        time.sleep(0.5)


def held_out(data_dir: Path, api: Api) -> tuple[pd.DataFrame, pd.Timestamp]:
    """CSV rows after the last week already in the DB."""
    first_origin = pd.Timestamp(api.get("/weeks/latest")["latest_complete_week"])
    sales = pd.read_csv(data_dir / "train.csv", usecols=["date", "store_nbr", "family", "sales", "onpromotion"], parse_dates=["date"])
    return sales[sales["date"] > first_origin].reset_index(drop=True), first_origin


def simulate(api: Api, data_dir: Path, sc: dict, weeks: int, speed: float, seed: int, stop: threading.Event | None = None) -> dict:
    rng = np.random.default_rng(seed)
    future, origin = held_out(data_dir, api)
    future["week"] = F.week_end(future["date"])
    # only weeks whose last day is in the CSV: the final partial week (2017-08-20) would never be complete
    available = sorted(w for w in future["week"].unique() if origin < w <= future["date"].max())
    weeks = min(weeks, len(available))
    log.info("scenario=%s origin=%s weeks=%d", sc["name"], origin.date(), weeks)

    if sc.get("kind") == "holiday_shock":
        day = (origin + pd.Timedelta(weeks=sc.get("start_week", 0) + 1) - pd.Timedelta(days=2)).strftime("%Y-%m-%d")
        api.post("/holidays", {"rows": [{"date": day, "type": "Event", "locale": "National", "locale_name": "Ecuador",
                                         "description": sc.get("description", "Simulated event"), "transferred": False}]})

    seen_alerts = {a["id"] for a in api.get("/mlops/alerts", include_acknowledged=True)}
    delayed: list[tuple[int, pd.DataFrame]] = []  # (arrival step, rows) for late_actuals
    wapes: list[float] = []
    for step in range(weeks):
        if stop is not None and stop.is_set():
            break
        target = pd.Timestamp(available[step])
        truth = future[future["week"] == target].drop(columns="week")
        planned = truth.assign(sales=None)
        if sc.get("kind") == "new_series" and step >= sc.get("start_week", 0):
            extra = truth[truth["store_nbr"] == truth["store_nbr"].min()].assign(store_nbr=sc.get("store_nbr", 99))
            truth = pd.concat([truth, extra])
        api.send_sales(planned)
        res = api.post("/forecast", {"origin_week": str((target - pd.Timedelta(weeks=1)).date())}, ok=(200, 201, 409)).json()
        if "error" in res:
            log.warning("week %s: forecast refused: %s", target.date(), res["error"]["message"])
        else:
            log.info("week %s: run %s, %d series", target.date(), res["run_id"], len(res["items"]))
        if speed:
            time.sleep(speed)

        actual = apply_faults(truth, sc, step, rng)
        on_time = not (sc.get("kind") == "late_actuals" and step >= sc.get("start_week", 0))
        if on_time:
            api.send_sales(actual)
        else:
            delayed.append((step + sc.get("delay_weeks", 2), actual))
        for arrive, rows in [d for d in delayed if d[0] <= step]:
            api.send_sales(rows)
            delayed.remove((arrive, rows))

        last = wait_for_metrics(api, target) if on_time and "error" not in res else []
        if last and last[0].get("wape") is not None:
            wapes.append(last[0]["wape"])
            log.info("week %s: WAPE=%.4f rel_MASE=%s bias=%s", target.date(), last[0]["wape"], last[0].get("rel_mase"), last[0].get("bias"))
    for _, rows in delayed:  # flush anything still late at the end
        api.send_sales(rows)

    alerts = [a for a in api.get("/mlops/alerts", include_acknowledged=True) if a["id"] not in seen_alerts]
    summary = {
        "scenario": sc["name"], "first_week": str(available[0].date()) if weeks else None,
        "weeks_simulated": step + 1 if weeks else 0,
        "mean_wape": round(float(np.mean(wapes)), 4) if wapes else None,
        "alerts_raised": len(alerts),
        "alert_kinds": sorted({a["kind"] for a in alerts}),
    }
    log.info("summary: %s", summary)
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--api", default=os.environ.get("API_URL", "http://localhost:8000"))
    p.add_argument("--api-key", default=os.environ.get("SIM_API_KEY", "dev-ml-key"), help="needs the ml_engineer role")
    p.add_argument("--data-dir", type=Path, default=ROOT / "data")
    p.add_argument("--scenario", default="normal")
    p.add_argument("--rewind", action="store_true", help="first delete all simulated weeks (back to the seed cutoff); needs DEMO_MODE")
    p.add_argument("--weeks", type=int, default=8)
    p.add_argument("--speed", type=float, default=0, help="seconds to wait between forecast and actuals")
    p.add_argument("--live", type=float, metavar="N", help="live clock: one simulated week every N seconds (overrides --speed)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--start-week", type=int, help="override: first week index with the fault")
    p.add_argument("--factor", type=float, help="override: multiplier for level_shift / promo_surge")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    sc = load_scenario(a.scenario, {"start_week": a.start_week, "factor": a.factor})
    api = Api(a.api, a.api_key)
    if a.rewind:
        log.info("rewind: %s", api.post("/mlops/simulator/reset", {}).json())
    summary = simulate(api, a.data_dir, sc, a.weeks, a.live if a.live else a.speed, a.seed)
    print(summary)


if __name__ == "__main__":
    main()
