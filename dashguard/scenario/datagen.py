"""Numeric helpers: seeded sub-streams, exact integer partitions, time series, axes, dates.

Everything is deterministic given a ``numpy`` Generator; nothing reads the clock.
"""
from __future__ import annotations

import math
import zlib
from datetime import date, timedelta

import numpy as np

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def sub_rng(seed: int, name: str) -> np.random.Generator:
    """Independent stream per concern, derived from the scenario seed."""
    return np.random.default_rng([int(seed) % (1 << 63), zlib.crc32(name.encode())])


# --------------------------------------------------------------------------- #
# Exact integer allocation
# --------------------------------------------------------------------------- #
def allocate(total: int, weights) -> list[int]:
    """Split integer ``total`` proportionally to ``weights``; parts sum exactly to ``total``."""
    w = np.asarray(weights, dtype=float).ravel()
    w = w / w.sum()
    raw = w * total
    base = np.floor(raw).astype(np.int64)
    rem = int(total - base.sum())
    order = np.argsort(-(raw - base), kind="stable")
    base[order[:rem]] += 1
    return [int(x) for x in base]


def skewed_parts(rng: np.random.Generator, total: int, n: int, sigma: float = 0.5,
                 min_gap: float = 0.04, descending: bool = False) -> list[int]:
    """Plausibly skewed (lognormal) split of ``total`` into ``n`` integers.

    Values are pairwise distinct with a relative gap of ``min_gap`` of the maximum where achievable,
    so argmax/argmin questions are never ambiguous.
    """
    best: list[int] = []
    best_gap = -1.0
    for _ in range(60):
        parts = allocate(total, rng.lognormal(0.0, sigma, n))
        s = sorted(parts)
        gap = min(b - a for a, b in zip(s, s[1:])) / max(1, s[-1]) if n > 1 else 1.0
        if gap > best_gap:
            best, best_gap = parts, gap
        if gap >= min_gap:
            break
    return sorted(best, reverse=True) if descending else best


# --------------------------------------------------------------------------- #
# Time series
# --------------------------------------------------------------------------- #
def _matrix_ok(m: np.ndarray) -> bool:
    """Unambiguous peaks: global max unique, per-series max unique, series levels distinct."""
    flat = np.sort(m.ravel())[::-1]
    if flat[0] - flat[1] < 0.02 * flat[0]:
        return False
    for row in m:
        r = np.sort(row)[::-1]
        if r[0] - r[1] < 0.02 * r[0]:
            return False
    means = np.sort(m.mean(axis=1))
    return bool(np.all(np.diff(means) >= 0.08 * means[-1])) if len(means) > 1 else True


def time_matrix(rng: np.random.Generator, total: int, n_series: int, n_t: int,
                period_hint: float = 4.0, prior=None) -> np.ndarray:
    """Integer matrix [series, time] summing exactly to ``total``.

    raw = series share x (trend) x (seasonality) x (series-specific drift) x (noise).
    """
    t = np.arange(n_t)
    x = t / max(1, n_t - 1) - 0.5  # -0.5 .. 0.5
    best = None
    for _ in range(60):
        shares = rng.lognormal(0.0, 0.25 if prior is not None else 0.45, n_series)
        if prior is not None:
            shares = shares * np.asarray(prior, dtype=float)
        slope = rng.uniform(-0.3, 0.4)
        amp = rng.uniform(0.04, 0.14)
        period = rng.uniform(max(2.5, period_hint - 1.5), period_hint + 2.0)
        phase = rng.uniform(0, 2 * np.pi)
        drift = rng.uniform(-0.2, 0.2, n_series)
        noise = rng.uniform(0.02, 0.06)
        base = 1 + 2 * slope * x
        seas = 1 + amp * np.sin(2 * np.pi * t / period + phase)
        raw = (shares[:, None] * base[None, :] * seas[None, :] * (1 + 2 * drift[:, None] * x[None, :])
               * (1 + rng.normal(0, noise, (n_series, n_t))))
        raw = np.clip(raw, 1e-6, None)
        m = np.array(allocate(total, raw), dtype=np.int64).reshape(n_series, n_t)
        best = m
        if _matrix_ok(m):
            break
    assert best is not None
    return best


# --------------------------------------------------------------------------- #
# Axes
# --------------------------------------------------------------------------- #
def nice_axis(vmax: float, headroom: float = 1.1) -> tuple[float, list[float]]:
    """Nice y_max >= headroom * vmax and tick list starting at 0 (4 to 7 ticks)."""
    target = max(vmax, 1e-9) * headroom
    e = math.floor(math.log10(target))
    steps = sorted(m * 10.0 ** k for k in range(e - 2, e + 1) for m in (1, 2, 5))
    for step in steps:
        n = int(math.ceil(target / step))
        if n * step < target:
            n += 1
        if 3 <= n <= 6:
            ticks = [round(i * step, 10) for i in range(n + 1)]
            return ticks[-1], ticks
    step = steps[-1]  # unreachable in practice
    n = int(math.ceil(target / step))
    return round(n * step, 10), [round(i * step, 10) for i in range(n + 1)]


# --------------------------------------------------------------------------- #
# Dates (derived from the seed only)
# --------------------------------------------------------------------------- #
def make_period(rng: np.random.Generator, n_t: int, resolution: str) -> dict:
    """x labels, wording and 'Updated' stamp for a seed-derived reporting period."""
    end = date(2026, 1, 11) + timedelta(days=int(rng.integers(0, 330)))
    hh, mm = int(rng.integers(5, 22)), int(rng.integers(0, 12)) * 5
    if resolution == "week":
        days = [end - timedelta(days=7 * (n_t - 1 - i)) for i in range(n_t)]
        labels = [f"W{d.isocalendar()[1]:02d}" for d in days]
        text = f"{labels[0]}-{labels[-1]} {days[-1].isocalendar()[0]}"
        adj, unit = "Weekly", "week"
    elif resolution == "day":
        days = [end - timedelta(days=n_t - 1 - i) for i in range(n_t)]
        labels = [f"{d.day:02d} {MONTHS[d.month - 1]}" for d in days]
        text = f"{labels[0]} - {labels[-1]} {days[-1].year}"
        adj, unit = "Daily", "day"
    else:  # month
        y, mth = end.year, end.month
        months = []
        for i in range(n_t):
            k = (y * 12 + mth - 1) - (n_t - 1 - i)
            months.append((k // 12, k % 12 + 1))
        labels = [MONTHS[mo - 1] for _, mo in months]
        text = f"{labels[0]} {months[0][0]} - {labels[-1]} {months[-1][0]}"
        adj, unit = "Monthly", "month"
    upd = end + timedelta(days=1 if resolution != "day" else 0)
    return {
        "x_labels": labels,
        "period_text": text,
        "adj": adj,
        "unit_word": unit,
        "updated": f"Updated {upd.day:02d} {MONTHS[upd.month - 1]} {upd.year} {hh:02d}:{mm:02d}",
    }
