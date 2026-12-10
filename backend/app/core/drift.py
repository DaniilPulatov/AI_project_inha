"""Drift statistics. Pure functions so the monitoring service can import them.

The training distribution of each numeric feature is stored as 101 quantiles
(0%, 1%, ..., 100%) in feature_reference. PSI uses decile bins taken from those
quantiles; KS compares the current empirical CDF with the reference CDF at the
reference quantile points.
"""

from __future__ import annotations

import numpy as np

PSI_NOTABLE = 0.2
QUANTILE_LEVELS = np.linspace(0, 1, 101)


def reference_stats(values) -> dict:
    """Summary of one training feature column for feature_reference."""
    v = np.asarray(values, dtype=float)
    finite = v[~np.isnan(v)]
    if finite.size == 0:
        return {"quantiles": [], "mean": None, "std": None, "nan_share": 1.0}
    return {
        "quantiles": np.quantile(finite, QUANTILE_LEVELS).round(6).tolist(),
        "mean": float(finite.mean()),
        "std": float(finite.std()),
        "nan_share": float(np.isnan(v).mean()),
    }


def _bin_edges(quantiles: list[float], n_bins: int = 10) -> np.ndarray:
    q = np.asarray(quantiles, dtype=float)
    idx = np.linspace(0, len(q) - 1, n_bins + 1).round().astype(int)
    inner = np.unique(q[idx][1:-1])  # duplicates collapse for discrete features
    return np.concatenate([[-np.inf], inner, [np.inf]])


def psi_from_shares(ref_share, cur_share, eps: float = 1e-4) -> float:
    """Population Stability Index between two bin-share vectors."""
    r = np.clip(np.asarray(ref_share, dtype=float), eps, None)
    c = np.clip(np.asarray(cur_share, dtype=float), eps, None)
    return float(np.sum((c - r) * np.log(c / r)))


def psi(reference_values, current_values, n_bins: int = 10) -> float:
    """PSI from two raw samples (bins = deciles of the reference)."""
    ref = np.asarray(reference_values, dtype=float)
    ref = ref[~np.isnan(ref)]
    return psi_from_quantiles(np.quantile(ref, QUANTILE_LEVELS).tolist(), current_values, n_bins, reference_values=ref)


def _ecdf(sorted_values: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Share of values <= each point (right-closed, so ties fall in the lower bin)."""
    return np.searchsorted(sorted_values, points, side="right") / sorted_values.size


def _ref_cdf(quantiles: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Reference share <= each point, read off the stored quantile function.
    With ties (discrete features) the HIGHEST level of a repeated value is used."""
    levels = np.linspace(0, 1, len(quantiles))
    return np.array([levels[quantiles <= p].max() if (quantiles <= p).any() else 0.0 for p in points])


def psi_from_quantiles(quantiles: list[float], current_values, n_bins: int = 10, reference_values=None) -> float:
    """PSI of current values against the stored reference quantiles.

    Bins are (edge_i, edge_i+1] with edges = reference deciles; tied deciles merge.
    Reference share per bin is read from the quantile levels (each decile = 10%)."""
    cur = np.asarray(current_values, dtype=float)
    cur = np.sort(cur[~np.isnan(cur)])
    if cur.size == 0 or not quantiles:
        return float("nan")
    inner = _bin_edges(quantiles, n_bins)[1:-1]
    if reference_values is not None:
        ref = np.sort(np.asarray(reference_values, dtype=float))
        ref_cdf = _ecdf(ref, inner)
    else:
        ref_cdf = _ref_cdf(np.asarray(quantiles, dtype=float), inner)
    ref_share = np.diff(np.concatenate([[0.0], ref_cdf, [1.0]]))
    cur_share = np.diff(np.concatenate([[0.0], _ecdf(cur, inner), [1.0]]))
    return psi_from_shares(ref_share, cur_share)


def ks_from_quantiles(quantiles: list[float], current_values) -> float:
    """Kolmogorov-Smirnov statistic: max |F_current(x) - F_reference(x)| over the
    reference quantile points (a second opinion next to PSI)."""
    cur = np.asarray(current_values, dtype=float)
    cur = np.sort(cur[~np.isnan(cur)])
    if cur.size == 0 or not quantiles:
        return float("nan")
    q = np.unique(np.asarray(quantiles, dtype=float))
    return float(np.max(np.abs(_ecdf(cur, q) - _ref_cdf(np.asarray(quantiles, dtype=float), q))))