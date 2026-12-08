"""Difficulty tiers: the ONE table of every knob that differs between the standard and the hard tier.

A tier changes how hard a task is to *solve*, never how its answer is *established*: reference
answers still come from the spec (``dashguard.tasks.truth``) and are re-derived independently from
the PNG pixels and the text layer by ``dashguard.validate``.

Three groups of numbers live here (nothing else in the code base hard-codes a tier-dependent value):

* ``plan``, ``density``: how many groups are built and how crowded the dashboards are;
* ``faults``, ``probes``: **generation** knobs, what the generator is allowed to produce;
* ``accept``: **validator** thresholds, what the independent re-derivation still accepts. Every
  acceptance floor sits below the matching generation range (so legitimate samples pass with margin)
  and at least ``SAFETY_FACTOR`` times above the pixel-measurement error in ``MEASUREMENT_ERROR``.

``TIER_TABLE_MARKDOWN`` is rendered into ``docs/ARCHITECTURE.md`` (a test keeps the two in sync).
This module is a leaf: it imports nothing from ``dashguard``, so the validator may read it.
The tier name of a task is stored as ``task.meta["tier"]`` for non-standard tiers only (a standard
task carries no tier key, which keeps the standard dataset byte-identical).
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Optional

STANDARD = "standard"
HARD = "hard"
TIER_NAMES: tuple[str, ...] = (STANDARD, HARD)

#: Largest pixel-measurement error of the independent validator, measured on the frozen standard
#: dataset (1,281 bars, 3,621 line markers, 534 legend swatches / end labels): bar-top error in px,
#: line-marker error in px, end-label ink distance to the palette colour in RGB units.
MEASUREMENT_ERROR = {"bar_px": 0.65, "line_px": 1.39, "ink_rgb": 12.0}
#: Smallest real plot (value-axis) height in the generated dashboards, px (3-row grid, one-row panel).
MIN_AXIS_PX = 169.0
#: Every acceptance floor must be at least this many times the measurement error it relies on.
SAFETY_FACTOR = 3.0


@dataclass(frozen=True)
class Density:
    """Overrides of ``scenario.CPLX`` ranges (inclusive) per complexity, plus the optional-widget rate."""

    ranges: dict  # complexity -> {key: (lo, hi)}; keys n_cat, n_series, n_t, table_rows, n_status
    extra_widget_p: float  # probability that complexity 3 gets its optional 8th widget


@dataclass(frozen=True)
class FaultKnobs:
    # value_mismatch
    value_rel_diff: tuple  # (lo, hi): relative difference of the corrupted copy (hard) / sampling range (standard)
    value_min_rel_diff: float  # corrupted copy must differ from the true value (and its printed text) by this much
    value_transposition_share: float  # share of corruptions made as an adjacent-digit transposition (1,284 -> 1,248)
    value_transposition_rel: tuple  # (lo, hi): relative difference a transposition must have to be used
    # label_geometry_mismatch
    label_gap_min_frac: float  # |printed - drawn| >= this share of the axis range
    label_gap_max_frac: Optional[float]  # ... and <= this share (None = unbounded above)
    label_gap_min_px_est: float  # also >= this many px on an assumed 550 px axis (0 = off)
    # status_threshold_mismatch
    status_margin_abs: Optional[float]  # value sits at least this far from the nearest threshold (None = band sampling)
    status_margin_rel: float  # ... and at most abs + rel * |threshold| away
    # legend_swap
    legend_pair: str  # "random" | "closest" (closest palette colours among the chart's series)


@dataclass(frozen=True)
class ProbeKnobs:
    min_gap_frac: float  # top-2 gap of bars / line points, share of the axis range (bar_argmax, line_peak, bar_compare)
    tolerance_frac: float  # NUMBER probes (bar_read_value, line_value_at): tolerance as share of the axis range
    table_min_rel_gap: float  # table_argmax: top-2 relative gap
    count_margin_frac: float  # table_count_above: distance of every cell to the threshold, share of the column range
    compare_gap_max_frac: float  # bar_compare: target gap between the two bars is drawn from [min_gap_frac, this]
    prefer_tight_gap_frac: Optional[float]  # bar_argmax / line_peak: prefer instances whose top-2 gap is below this


@dataclass(frozen=True)
class Accept:
    """Validator thresholds (see dashguard/validate/README.md)."""

    min_rel_diff: float  # value_mismatch: printed copies differ by at least this relative amount
    min_label_gap_px: float  # label_geometry: measured |label - bar| in real pixels ...
    min_label_gap_frac: float  # ... and as a share of the labelled axis
    min_swatch_dist: float  # legend_swap: RGB distance between the swapped swatch and the line colour
    probe_min_gap_px: float  # bar_argmax / bar_compare / line_peak: top-2 gap in measured pixels
    table_min_rel_gap: float  # table_argmax: top-2 relative gap of the printed column
    count_min_margin_frac: float  # table_count_above: nearest cell to the threshold, share of the column range
    geometry_agree_frac: float  # NUMBER probes: measured value within this share of the stated tolerance
    min_status_margin: float  # status lights: printed value at least this far from every printed threshold (0 = off)


@dataclass(frozen=True)
class Tier:
    name: str
    description: str
    default_seed: int
    complexities: tuple
    n_per_fault: int
    n_clean: int
    probes_per_group: int
    density: Density
    faults: FaultKnobs
    probes: ProbeKnobs
    accept: Accept


_STANDARD_DENSITY = Density(
    ranges={
        1: dict(n_cat=(4, 5), n_series=(2, 2), n_t=(6, 8), table_rows=(4, 5), n_status=(3, 4)),
        2: dict(n_cat=(5, 6), n_series=(2, 3), n_t=(8, 10), table_rows=(4, 6), n_status=(4, 5)),
        3: dict(n_cat=(6, 8), n_series=(3, 4), n_t=(10, 12), table_rows=(5, 6), n_status=(5, 6)),
    },
    extra_widget_p=0.6,
)

TIERS: dict[str, Tier] = {
    STANDARD: Tier(
        name=STANDARD,
        description="Frozen standard dataset: clearly visible faults, three complexity levels.",
        default_seed=20261204,
        complexities=(1, 2, 3),
        n_per_fault=12,
        n_clean=12,
        probes_per_group=2,
        density=_STANDARD_DENSITY,
        faults=FaultKnobs(
            value_rel_diff=(0.10, 0.40), value_min_rel_diff=0.08, value_transposition_share=0.0,
            value_transposition_rel=(0.0, 0.0),
            label_gap_min_frac=0.22, label_gap_max_frac=None, label_gap_min_px_est=60.0,
            status_margin_abs=None, status_margin_rel=0.0, legend_pair="random"),
        probes=ProbeKnobs(min_gap_frac=0.08, tolerance_frac=0.06, table_min_rel_gap=0.02, count_margin_frac=0.03,
                          compare_gap_max_frac=0.35, prefer_tight_gap_frac=None),
        accept=Accept(
            min_rel_diff=0.08 - 1e-6, min_label_gap_px=30.0, min_label_gap_frac=0.12, min_swatch_dist=60.0,
            probe_min_gap_px=12.0, table_min_rel_gap=0.01, count_min_margin_frac=0.015,
            geometry_agree_frac=0.5, min_status_margin=0.0),
    ),
    HARD: Tier(
        name=HARD,
        description=("Separate hard tier: complexity 3 only, denser dashboards, subtler faults and tighter "
                     "probe geometry; every reference answer is still re-derived from pixels and text."),
        default_seed=20261205,
        complexities=(3,),
        n_per_fault=8,
        n_clean=8,
        probes_per_group=1,
        density=Density(
            # table_rows stays 5-6: with 8 panels on the 3x4 grid every table sits in a one-row panel (cap: 5 body rows)
            ranges={3: dict(n_cat=(8, 8), n_series=(4, 4), n_t=(12, 12), table_rows=(5, 6), n_status=(6, 6))},
            extra_widget_p=1.0),
        faults=FaultKnobs(
            value_rel_diff=(0.02, 0.05), value_min_rel_diff=0.02, value_transposition_share=0.6,
            value_transposition_rel=(0.015, 0.06),
            label_gap_min_frac=0.10, label_gap_max_frac=0.14, label_gap_min_px_est=0.0,
            status_margin_abs=0.2, status_margin_rel=0.04, legend_pair="closest"),
        probes=ProbeKnobs(min_gap_frac=0.06, tolerance_frac=0.05, table_min_rel_gap=0.01, count_margin_frac=0.02,
                          compare_gap_max_frac=0.18, prefer_tight_gap_frac=0.12),
        accept=Accept(
            min_rel_diff=0.015, min_label_gap_px=15.0, min_label_gap_frac=0.09, min_swatch_dist=60.0,
            probe_min_gap_px=9.0, table_min_rel_gap=0.005, count_min_margin_frac=0.01,
            geometry_agree_frac=0.5, min_status_margin=0.1),
    ),
}


def get_tier(name: Optional[str]) -> Tier:
    """Tier by name; ``None`` means the standard tier. Unknown names raise ``ValueError``."""
    key = STANDARD if name is None else str(name)
    if key not in TIERS:
        raise ValueError(f"unknown tier {name!r}; choose one of {list(TIER_NAMES)}")
    return TIERS[key]


def tier_of(task_meta: Optional[dict]) -> str:
    """Tier name recorded in a task's ``meta`` (absent = standard; an unknown value counts as standard)."""
    name = (task_meta or {}).get("tier")
    return name if name in TIERS else STANDARD


def accept_floors_ok(t: Tier) -> list[str]:
    """Consistency problems of one tier's acceptance thresholds against the generation ranges and the
    measurement error (empty list = consistent). Used by the unit tests."""
    a, f, p = t.accept, t.faults, t.probes
    out: list[str] = []
    err = MEASUREMENT_ERROR
    if a.min_rel_diff > f.value_min_rel_diff:
        out.append("min_rel_diff above the generation minimum")
    if a.min_label_gap_frac > f.label_gap_min_frac:
        out.append("min_label_gap_frac above the generation minimum")
    if a.min_label_gap_px > f.label_gap_min_frac * MIN_AXIS_PX:
        out.append("min_label_gap_px above the smallest generated gap in pixels")
    if a.min_label_gap_px < SAFETY_FACTOR * err["bar_px"]:
        out.append("min_label_gap_px below SAFETY_FACTOR x bar measurement error")
    if a.probe_min_gap_px > p.min_gap_frac * MIN_AXIS_PX:
        out.append("probe_min_gap_px above the smallest generated gap in pixels")
    if a.probe_min_gap_px < SAFETY_FACTOR * 2 * err["line_px"]:
        out.append("probe_min_gap_px below SAFETY_FACTOR x the error of a difference of two markers")
    if a.geometry_agree_frac * p.tolerance_frac * MIN_AXIS_PX < SAFETY_FACTOR * err["line_px"]:
        out.append("half the NUMBER tolerance is below SAFETY_FACTOR x line-marker error")
    if a.min_swatch_dist < SAFETY_FACTOR * err["ink_rgb"]:
        out.append("min_swatch_dist below SAFETY_FACTOR x end-label ink error")
    if a.table_min_rel_gap > p.table_min_rel_gap or a.count_min_margin_frac > p.count_margin_frac:
        out.append("table acceptance floors above the generation values")
    if f.status_margin_abs is not None and a.min_status_margin > f.status_margin_abs:
        out.append("min_status_margin above the generated margin")
    return out


# --------------------------------------------------------------------------- documentation table
_ROWS: list[tuple[str, str, str]] = [
    # (knob label, attribute path, note)
    ("build: complexities", "complexities", "groups per complexity level"),
    ("build: n_per_fault / n_clean / probes_per_group", "plan", "CLI defaults of `build`"),
    ("density: n_cat, n_series, n_t, table_rows, n_status (complexity 3)", "density", "ranges of `scenario.CPLX[3]`"),
    ("density: probability of the optional 8th widget", "density.extra_widget_p", ""),
    ("value_mismatch: relative difference", "faults.value_rel_diff", "also the sampling range"),
    ("value_mismatch: minimum relative difference", "faults.value_min_rel_diff", "vs true value and printed text"),
    ("value_mismatch: share of digit transpositions", "faults.value_transposition_share", "1,284 vs 1,248"),
    ("value_mismatch: relative difference of a transposition", "faults.value_transposition_rel", "used only inside this range"),
    ("label_geometry: gap >= (share of axis range)", "faults.label_gap_min_frac", ""),
    ("label_geometry: gap <= (share of axis range)", "faults.label_gap_max_frac", ""),
    ("label_geometry: gap >= px on an assumed 550 px axis", "faults.label_gap_min_px_est", "0 = off"),
    ("status: value at least this far from a threshold", "faults.status_margin_abs", "- = uniform in the band"),
    ("status: ... and at most abs + rel x threshold", "faults.status_margin_rel", ""),
    ("legend_swap: swapped pair", "faults.legend_pair", "closest = nearest palette colours"),
    ("probes: top-2 gap (share of axis range)", "probes.min_gap_frac", "bar_argmax, bar_compare, line_peak"),
    ("probes: NUMBER tolerance (share of axis range)", "probes.tolerance_frac", "bar_read_value, line_value_at"),
    ("probes: table_argmax top-2 relative gap", "probes.table_min_rel_gap", ""),
    ("probes: table_count_above margin (share of column range)", "probes.count_margin_frac", ""),
    ("probes: bar_compare largest target gap", "probes.compare_gap_max_frac", "share of the axis range"),
    ("probes: prefer instances with a top-2 gap below", "probes.prefer_tight_gap_frac", "bar_argmax, line_peak; - = off"),
    ("validator: value_mismatch min relative difference", "accept.min_rel_diff", ""),
    ("validator: label gap min px", "accept.min_label_gap_px", "real pixels"),
    ("validator: label gap min share of axis", "accept.min_label_gap_frac", ""),
    ("validator: legend swatch distance (RGB)", "accept.min_swatch_dist", ""),
    ("validator: probe top-2 gap min px", "accept.probe_min_gap_px", "measured pixels"),
    ("validator: table top-2 relative gap", "accept.table_min_rel_gap", ""),
    ("validator: count-above margin (share of range)", "accept.count_min_margin_frac", ""),
    ("validator: NUMBER probe measured vs tolerance", "accept.geometry_agree_frac", "share of the stated tolerance"),
    ("validator: status value margin to thresholds", "accept.min_status_margin", "0 = not checked"),
]


def _get(t: Tier, path: str):
    if path == "plan":
        return f"{t.n_per_fault} / {t.n_clean} / {t.probes_per_group}"
    if path == "density":
        r = t.density.ranges[3]
        return "; ".join(f"{k} {v[0]}-{v[1]}" if v[0] != v[1] else f"{k} {v[0]}" for k, v in r.items())
    obj = t
    for part in path.split("."):
        obj = getattr(obj, part)
    return obj


def _fmt(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, tuple):
        return f"{v[0]:g} to {v[1]:g}" if len(v) == 2 else ", ".join(str(x) for x in v)
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def tier_table_markdown() -> str:
    """The knob table of ``docs/ARCHITECTURE.md`` (generated, so code and docs cannot drift apart)."""
    s, h = TIERS[STANDARD], TIERS[HARD]
    lines = ["| Knob | standard | hard | note |", "|---|---|---|---|"]
    for label, path, note in _ROWS:
        lines.append(f"| {label} | {_fmt(_get(s, path))} | {_fmt(_get(h, path))} | {note} |")
    return "\n".join(lines)


TIER_TABLE_MARKDOWN = tier_table_markdown()

# every dataclass field must be documented in the table (checked by the tests)
DOCUMENTED_FIELDS = {f.name for cls in (FaultKnobs, ProbeKnobs, Accept) for f in fields(cls)}
