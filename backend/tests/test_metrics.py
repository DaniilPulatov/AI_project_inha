"""Metric definitions on tiny hand-computed examples."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from app.core import drift, metrics


def test_wape_and_bias():
    y, p = [10, 20, 30], [12, 18, 33]
    assert metrics.wape(y, p) == pytest.approx((2 + 2 + 3) / 60)
    assert metrics.bias(y, p) == pytest.approx((63 - 60) / 60)


def test_rmsle():
    assert metrics.rmsle([0, np.e - 1], [0, 0]) == pytest.approx(np.sqrt(0.5))


def test_mase_scale_and_mase():
    tr = pd.DataFrame({"store_nbr": [1] * 4, "family": ["A"] * 4, "date": pd.date_range("2017-01-01", periods=4, freq="W"),
                       "sales": [10, 12, 11, 15]})
    scale = metrics.mase_scale(tr)
    assert scale["scale"].iloc[0] == pytest.approx((2 + 1 + 4) / 3)
    val = pd.DataFrame({"store_nbr": [1, 1], "family": ["A", "A"], "sales": [14, 16]})
    assert metrics.mase(val, [15, 15], scale) == pytest.approx(1 / (7 / 3))


def test_relative_mase():
    assert metrics.relative_mase([10, 20], [11, 19], [12, 16]) == pytest.approx(2 / 6)


def test_evaluate_reports_naive_and_rel_mase():
    df = pd.DataFrame({"store_nbr": [1, 1], "family": ["A", "A"], "sales": [10.0, 20.0], "prediction": [11.0, 19.0],
                       "naive_prediction": [12.0, 16.0]})
    out = metrics.evaluate(df)
    assert out["rel_mase"] == pytest.approx(2 / 6, abs=1e-6)
    assert out["wape"] == pytest.approx(2 / 30, abs=1e-6)
    assert "naive_wape" in out


def test_psi_identical_is_zero_and_shift_is_large():
    rng = np.random.default_rng(0)
    ref = rng.normal(0, 1, 5000)
    assert drift.psi(ref, ref) == pytest.approx(0, abs=1e-6)
    assert drift.psi(ref, ref + 2) > 0.2


def test_psi_hand_computed():
    assert drift.psi_from_shares([0.5, 0.5], [0.25, 0.75]) == pytest.approx(
        (0.25 - 0.5) * np.log(0.25 / 0.5) + (0.75 - 0.5) * np.log(0.75 / 0.5))


def test_psi_from_reference_quantiles():
    rng = np.random.default_rng(1)
    ref = rng.normal(0, 1, 5000)
    stats = drift.reference_stats(ref)
    assert drift.psi_from_quantiles(stats["quantiles"], rng.normal(0, 1, 2000)) < 0.05
    assert drift.psi_from_quantiles(stats["quantiles"], rng.normal(1.5, 1, 2000)) > 0.2
