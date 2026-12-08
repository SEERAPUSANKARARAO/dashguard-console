"""Deterministic, pure-Python truth functions for probe tasks.

Every function reads what is *drawn* (``drawn_values``, ``drawn_state``, printed text) and returns
``None`` when the answer would be ambiguous. That is the unambiguity guarantee: a template only
emits a task when its truth function returns a value, so ties and near-ties are rejected at the
source instead of being filtered later.

Unambiguity thresholds (fractions of the axis range, i.e. of the visible chart height):
* bar_argmax / line_peak: the top-2 gap must be >= ``MIN_GAP_FRAC`` (8%, about 44 px at 550 px).
* bar_compare: the two bars differ by >= ``MIN_GAP_FRAC``.
* table_argmax: top-2 relative gap >= ``MIN_REL_GAP_TABLE`` (values are printed, so any gap is
  readable; the margin only guards against near-equal printed numbers).
* table_count_above: the threshold sits at least ``MIN_MARGIN_FRAC`` of the column range away from
  every cell.
"""
from __future__ import annotations

import math
import re
from typing import Optional, Sequence

from dashguard.models import KpiCard, StatusItem, TableWidget
from dashguard.tiers import STANDARD, TIERS

# standard-tier values (the hard tier passes its own through the function parameters; see dashguard/tiers.py)
MIN_GAP_FRAC = TIERS[STANDARD].probes.min_gap_frac  # 0.08
MIN_REL_GAP_TABLE = TIERS[STANDARD].probes.table_min_rel_gap  # 0.02
MIN_MARGIN_FRAC = TIERS[STANDARD].probes.count_margin_frac  # 0.03
TOLERANCE_FRAC = TIERS[STANDARD].probes.tolerance_frac  # 0.06, bar_read_value / line_value_at, fraction of the axis range
MIN_SEPARATION_FRAC = 0.06  # line_value_at: other series must be this far from the probed point

_NUM = re.compile(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+]?\d+(?:\.\d+)?")
_MAGNITUDE_SUFFIX = re.compile(r"\d\s?[kKmMbB]\b")


def parse_number(text: str) -> Optional[float]:
    """First number in ``text`` (thousands separators, sign, decimals), else None."""
    m = _NUM.search(text.replace("−", "-"))
    if not m:
        return None
    return float(m.group(0).replace(",", ""))


def parse_plain_number(text: str) -> Optional[float]:
    """Like ``parse_number`` but None for magnitude suffixes ("1.2M", "3 k") whose numeric answer
    would be ambiguous (1.2 vs 1,200,000)."""
    if _MAGNITUDE_SUFFIX.search(text):
        return None
    return parse_number(text)


def decimals_of(text: str) -> int:
    m = _NUM.search(text)
    if not m or "." not in m.group(0):
        return 0
    return len(m.group(0).split(".")[1])


# --------------------------------------------------------------------------- #
# ranking truths
# --------------------------------------------------------------------------- #
def _top_two(values: Sequence[float]) -> Optional[tuple[int, float]]:
    """(index of max, gap to the runner-up) or None for fewer than two values."""
    if len(values) < 2:
        return None
    order = sorted(range(len(values)), key=lambda i: (-values[i], i))
    return order[0], values[order[0]] - values[order[1]]


def argmax_unique(values: Sequence[float], min_gap: float) -> Optional[int]:
    """Index of the maximum if it beats the runner-up by more than 0 and at least ``min_gap``."""
    tt = _top_two(values)
    if tt is None:
        return None
    idx, gap = tt
    return idx if gap > 0 and gap >= min_gap else None


def top_gap_frac(values: Sequence[float], axis_range: float, kind: str = "max") -> Optional[float]:
    tt = _top_two(_signed(values, kind))
    return None if tt is None or axis_range <= 0 else tt[1] / axis_range


def _signed(values: Sequence[float], kind: str) -> list[float]:
    """Values oriented so the wanted extreme ("max" or "min") is the maximum."""
    if kind not in ("max", "min"):
        raise ValueError(f"kind must be 'max' or 'min', got {kind!r}")
    return list(values) if kind == "max" else [-v for v in values]


def bar_argmax(values: Sequence[float], axis_range: float, min_gap_frac: float = MIN_GAP_FRAC,
               kind: str = "max") -> Optional[int]:
    """Index of the tallest ("max") or shortest ("min") bar, None if it is not unique by the guard gap."""
    return argmax_unique(_signed(values, kind), min_gap_frac * axis_range)


def line_peak(values: Sequence[float], axis_range: float, min_gap_frac: float = MIN_GAP_FRAC,
              kind: str = "max") -> Optional[int]:
    """Index of the highest ("max") or lowest ("min") point, None if not unique by the guard gap."""
    return argmax_unique(_signed(values, kind), min_gap_frac * axis_range)


def bar_compare(a: float, b: float, axis_range: float, min_gap_frac: float = MIN_GAP_FRAC) -> Optional[bool]:
    """True if bar a is taller than bar b; None when they differ by less than the guard gap."""
    if abs(a - b) <= 0 or abs(a - b) < min_gap_frac * axis_range:
        return None
    return a > b


def table_argmax(values: Sequence[float], min_rel_gap: float = MIN_REL_GAP_TABLE,
                 kind: str = "max") -> Optional[int]:
    """Index of the highest ("max") or lowest ("min") printed value, None if the runner-up is too close."""
    sv = _signed(values, kind)
    tt = _top_two(sv)
    if tt is None:
        return None
    idx, gap = tt
    return idx if gap > 0 and gap >= min_rel_gap * max(abs(sv[idx]), 1e-12) else None


def count_above(values: Sequence[float], threshold: float, min_margin: float) -> Optional[int]:
    """Number of values strictly above ``threshold``; None if any value is within ``min_margin``."""
    if any(abs(v - threshold) <= max(min_margin, 0.0) for v in values):
        return None
    return sum(1 for v in values if v > threshold)


# --------------------------------------------------------------------------- #
# printed-text truths (KPI cards, tables)
# --------------------------------------------------------------------------- #
def kpi_value(w: KpiCard) -> Optional[float]:
    """The number actually printed on the card."""
    return parse_plain_number(w.printed_text)


def table_cell(w: TableWidget, r: int, c: int) -> Optional[float]:
    if not (0 <= r < len(w.cells) and 0 <= c < len(w.cells[r])):
        return None
    return parse_plain_number(w.cells[r][c])


def data_rows(w: TableWidget) -> list[int]:
    """Row indices excluding the total row."""
    n = len(w.row_labels)
    return list(range(n - 1 if w.total_row else n))


def table_column(w: TableWidget, c: int) -> Optional[list[float]]:
    """Printed numeric values of column ``c`` over the data rows, None if any is not a number."""
    vals = [table_cell(w, r, c) for r in data_rows(w)]
    return None if not vals or any(v is None for v in vals) else [float(v) for v in vals]


# --------------------------------------------------------------------------- #
# status truths (drawn light colour)
# --------------------------------------------------------------------------- #
def status_count(items: Sequence[StatusItem], state: str) -> int:
    return sum(1 for it in items if it.drawn_state == state)


def status_state_of(items: Sequence[StatusItem], name: str) -> Optional[str]:
    """Drawn state of the (unique) item called ``name``; None if absent or duplicated."""
    hits = [it for it in items if it.name == name]
    return hits[0].drawn_state if len(hits) == 1 else None


# --------------------------------------------------------------------------- #
# small shared helpers
# --------------------------------------------------------------------------- #
def all_unique(xs: Sequence[str]) -> bool:
    return len(set(xs)) == len(xs)


def near_tick(value: float, ticks: Sequence[float], axis_range: float) -> float:
    """Distance (fraction of the axis range) from ``value`` to the nearest gridline."""
    if not ticks or axis_range <= 0:
        return 1.0
    return min(abs(value - t) for t in ticks) / axis_range


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))
