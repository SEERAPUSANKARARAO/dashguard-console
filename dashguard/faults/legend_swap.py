"""legend_swap: two legend swatch colours are exchanged, so the legend contradicts the lines."""
from __future__ import annotations

import numpy as np

import math

from dashguard.models import DashboardSpec, FaultRecord, FaultType, LineChart
from dashguard.tiers import STANDARD, get_tier

MAGNITUDE = 0.8
HARD_MAGNITUDE = 0.5  # the swapped colours are the two most similar ones of the palette


def _clean_legend(w: LineChart) -> bool:
    """Legend equals the (name, colour) pairs of the series, so a swap really creates a conflict."""
    names = [s.name for s in w.series]
    if len(set(names)) != len(names) or len(w.legend) != len(w.series):
        return False
    by_name = {s.name: s.color_key for s in w.series}
    return all(e.name in by_name and by_name[e.name] == e.color_key for e in w.legend)


def _pairs(w: LineChart) -> list[tuple[int, int]]:
    n = len(w.legend)
    return [(a, b) for a in range(n) for b in range(a + 1, n) if w.legend[a].color_key != w.legend[b].color_key]


def colour_distance(theme: str, key_a: str, key_b: str) -> float:
    """RGB distance between two palette slots of a theme."""
    from dashguard.render.palette import hex_to_rgb, series_color

    return math.dist(hex_to_rgb(series_color(theme, key_a)), hex_to_rgb(series_color(theme, key_b)))


def closest_pairs(spec: DashboardSpec, w: LineChart) -> list[tuple[int, int]]:
    """Legend index pairs with the smallest palette distance (ties kept)."""
    pairs = _pairs(w)
    if not pairs:
        return []
    d = {p: round(colour_distance(spec.theme.name, w.legend[p[0]].color_key, w.legend[p[1]].color_key), 6) for p in pairs}
    best = min(d.values())
    return [p for p in pairs if d[p] == best]


def candidates(spec: DashboardSpec, tier: str = STANDARD) -> list[tuple[int, int, int]]:
    """(widget index, legend a, legend b); the hard tier keeps only the pair of most similar colours."""
    hard = get_tier(tier).faults.legend_pair == "closest"
    out = []
    for wi, w in enumerate(spec.widgets):
        if isinstance(w, LineChart) and not w.blank and w.end_labels and _clean_legend(w):
            out.extend((wi, a, b) for a, b in (closest_pairs(spec, w) if hard else _pairs(w)))
    return out


def inject(spec: DashboardSpec, rng: np.random.Generator, tier: str = STANDARD) -> FaultRecord:
    cands = candidates(spec, tier)
    wi, a, b = cands[int(rng.integers(len(cands)))]
    w = spec.widgets[wi]
    ea, eb = w.legend[a], w.legend[b]
    old = {ea.name: ea.color_key, eb.name: eb.color_key}
    ea.color_key, eb.color_key = eb.color_key, ea.color_key
    names = [ea.name, eb.name]
    return FaultRecord(
        fault_type=FaultType.LEGEND_SWAP,
        widget_id=w.id,
        widget_title=w.title,
        element=names[int(rng.integers(2))],
        evidence_widget_ids=[w.id],  # end labels in the series colour live in the same panel
        details={
            "swapped_names": names,
            "series_colors": old,
            "legend_colors": {ea.name: ea.color_key, eb.name: eb.color_key},
            **({"swatch_distance": colour_distance(spec.theme.name, *old.values())} if tier != STANDARD else {}),
        },
        magnitude=MAGNITUDE if tier == STANDARD else HARD_MAGNITUDE,
    )
