"""label_geometry_mismatch: a bar's printed label disagrees with its drawn height."""
from __future__ import annotations

import numpy as np

from dashguard.models import BarChart, DashboardSpec, FaultRecord, FaultType, fmt_number

from dashguard.tiers import STANDARD, TIERS, get_tier

from ._common import axis_px, clip01, to_float

MIN_GAP_FRAC = TIERS[STANDARD].faults.label_gap_min_frac  # 0.22, of the axis range
MIN_GAP_PX = TIERS[STANDARD].faults.label_gap_min_px_est  # 60, at render size
LO_FRAC, HI_FRAC = 0.05, 0.98  # allowed range of the altered value, as fractions of y_max
MAGNITUDE_FULL = 0.50


def min_gap_frac(spec: DashboardSpec, w: BarChart, tier: str = STANDARD) -> float:
    kn = get_tier(tier).faults
    return max(kn.label_gap_min_frac, kn.label_gap_min_px_est / axis_px(spec, w.horizontal))


def _bar_ok(w: BarChart, i: int) -> bool:
    """Bar i is currently clean: label shown and equal to the formatted drawn value."""
    if i >= len(w.printed_labels) or not w.printed_labels[i]:
        return False
    if w.printed_labels[i] != fmt_number(w.drawn_values[i], w.label_decimals):
        return False
    return 0 <= w.drawn_values[i] <= w.y_max


def _ranges(spec: DashboardSpec, w: BarChart, i: int, tier: str = STANDARD) -> list[tuple[float, float]]:
    """Feasible [lo, hi] intervals for the altered value of bar i (up and/or down)."""
    v, ymax = w.drawn_values[i], w.y_max
    # margin covers label rounding (label_decimals) and the 2-decimal rounding of altered heights
    slack = 0.5 * 10.0 ** (-w.label_decimals) + 0.01
    g = min_gap_frac(spec, w, tier) * ymax + slack
    lo, hi = LO_FRAC * ymax, HI_FRAC * ymax
    gmax = get_tier(tier).faults.label_gap_max_frac
    out = []
    if gmax is None:
        if v + g <= hi:
            out.append((v + g, hi))
        if v - g >= lo:
            out.append((lo, v - g))
    else:  # bounded gap (hard tier): the printed gap stays within [min, max] of the axis range
        g_hi = gmax * ymax - slack
        if v + g <= min(hi, v + g_hi):
            out.append((v + g, min(hi, v + g_hi)))
        if max(lo, v - g_hi) <= v - g:
            out.append((max(lo, v - g_hi), v - g))
    return out


def candidates(spec: DashboardSpec, tier: str = STANDARD) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for wi, w in enumerate(spec.widgets):
        if not isinstance(w, BarChart) or w.blank or not w.show_value_labels or w.y_max <= 0:
            continue
        if not (len(w.categories) == len(w.drawn_values) == len(w.printed_labels)):
            continue
        for i in range(len(w.categories)):
            if _bar_ok(w, i) and _ranges(spec, w, i, tier):
                out.append((wi, i))
    return out


def inject(spec: DashboardSpec, rng: np.random.Generator, tier: str = STANDARD) -> FaultRecord:
    cands = candidates(spec, tier)
    wi, i = cands[int(rng.integers(len(cands)))]
    w = spec.widgets[wi]
    assert isinstance(w, BarChart)
    orig_v, orig_label = w.drawn_values[i], w.printed_labels[i]
    ranges = _ranges(spec, w, i, tier)
    lo, hi = ranges[int(rng.integers(len(ranges)))]
    new_val = float(rng.uniform(lo, hi))
    leaky = bool(w.annotation_text) or bool(w.ext.get("content_also_in"))
    # A changed label breaks text-level consistency (sums, duplicate tables); a changed height does
    # not, so it is the purely visual variant. When text evidence exists elsewhere ALWAYS change the
    # geometry, otherwise a text-only solver could find the fault from the printed numbers alone
    # (the validator measured 3.4% of 'visual' audits leaking this way with a 75/25 mix).
    change_geometry = True if leaky else bool(rng.random() < 0.5)
    if change_geometry:
        w.drawn_values[i] = round(new_val, 2)
        drawn, changed = w.drawn_values[i], "geometry"
        printed = to_float(orig_label)
    else:
        w.printed_labels[i] = fmt_number(new_val, w.label_decimals)
        drawn, changed = orig_v, "label"
        printed = to_float(w.printed_labels[i])
    if printed is None:  # pragma: no cover - labels are produced by fmt_number
        raise ValueError("unparseable bar label")
    gap = abs(printed - drawn) / w.y_max
    return FaultRecord(
        fault_type=FaultType.LABEL_GEOMETRY_MISMATCH,
        widget_id=w.id,
        widget_title=w.title,
        element=w.categories[i],
        evidence_widget_ids=[w.id],
        details={
            "index": i,
            "category": w.categories[i],
            "drawn_value": drawn,
            "printed_value": printed,
            "gap_frac_of_axis": gap,
            "changed": changed,
            "original_drawn_value": orig_v,
            "original_label": orig_label,
            "axis_range": w.y_max,
            "gap_px_est": gap * axis_px(spec, w.horizontal),
            "text_detectable": changed == "label" and leaky,
        },
        magnitude=clip01(gap / MAGNITUDE_FULL),
    )
