"""Independent re-derivation of probe answers from the rendered artifacts.

Each probe question names its targets in double quotes (panel title, category, row, series ...). The
quoted names are looked up in the *text layer*; the value is then read either from the text layer
(KPI, table: printed numbers) or measured from the PNG pixels (bars, lines, status lights, series
colours). Nothing is read from the spec, the fault record or the stored answer; the result is compared
with ``Task.answer`` by ``checks``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

from dashguard.models import RenderMeta

from . import _measure as M
from ._text import TextLayer, decimals, norm, parse_num, quoted_strings, table_view

# unambiguity thresholds of the standard tier (documented in README.md). The hard tier passes its own
# through ``rederive(..., th=...)``; the numbers live in dashguard/tiers.py (``Accept``), a test keeps them equal.
MIN_GAP_PX = 12.0  # top-2 gap of bars / line points in real pixels
MIN_REL_GAP_TABLE = 0.01  # top-2 relative gap of a printed table column
MIN_MARGIN_FRAC_TABLE = 0.015  # distance of every cell to a count threshold, fraction of the column range
GEOMETRY_AGREE_FRAC = 0.5  # measured value must be within this fraction of the stated tolerance
DEFAULT_TH = {"min_gap_px": MIN_GAP_PX, "table_min_rel_gap": MIN_REL_GAP_TABLE,
              "count_min_margin_frac": MIN_MARGIN_FRAC_TABLE}

_WORD_STATE = {"green": "ok", "amber": "warn", "red": "alert"}


@dataclass
class Derived:
    ok: bool = False
    value: Any = None
    detail: str = ""
    margin: Optional[float] = None  # ambiguity margin (px for geometry, relative for tables), None = n/a
    min_margin: Optional[float] = None
    kind: str = "text"  # "text" | "pixel": which evidence path produced the value
    widget_id: Optional[str] = None
    missing: list[str] = field(default_factory=list)  # quoted names absent from the text layer
    ambiguous: list[str] = field(default_factory=list)  # quoted names present more than once
    th: dict = field(default_factory=lambda: dict(DEFAULT_TH))  # unambiguity thresholds of the task's tier

    @property
    def margin_ok(self) -> bool:
        return self.margin is None or self.min_margin is None or self.margin >= self.min_margin


def _one_widget(tl: TextLayer, title: str, d: Derived) -> Optional[str]:
    ids = tl.wids_by_title(title)
    if not ids:
        d.missing.append(title)
        return None
    if len(ids) > 1:
        d.ambiguous.append(title)
        return None
    return ids[0]


def _extreme(question: str) -> str:
    q = question.casefold()
    return "min" if ("lowest" in q or "shortest" in q or "smallest" in q) else "max"


def _fail(d: Derived, msg: str) -> Derived:
    d.ok = False
    d.detail = msg
    return d


# --------------------------------------------------------------------------- text-layer probes
def read_kpi(q: str, names: list[str], tl: TextLayer, d: Derived) -> Derived:
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return _fail(d, "KPI card title not found once in the text layer")
    vals = tl.of(wid, "kpi_value")
    if len(vals) != 1 or parse_num(vals[0].text) is None:
        return _fail(d, f"card has {len(vals)} kpi_value items")
    d.widget_id, d.ok, d.value = wid, True, parse_num(vals[0].text)
    d.detail = f"printed '{vals[0].text}'"
    return d


def _table_target(names, tl, d, need_row=False):
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return None, None
    tv = table_view(tl, wid)
    d.widget_id = wid
    if tv is None:
        d.detail = "no table structure in the text layer"
    return wid, tv


def table_lookup(q, names, tl, d):
    wid, tv = _table_target(names, tl, d)
    if tv is None:
        return _fail(d, d.detail or "table not found")
    rows, cols = tv.row_index(names[1]), tv.col_index(names[2])
    if not rows:
        d.missing.append(names[1])
    if not cols:
        d.missing.append(names[2])
    if len(rows) > 1:
        d.ambiguous.append(names[1])
    if len(cols) > 1:
        d.ambiguous.append(names[2])
    if len(rows) != 1 or len(cols) != 1:
        return _fail(d, "row or column label not found exactly once")
    v = tv.value(rows[0], cols[0])
    if v is None:
        return _fail(d, "cell is empty or not numeric")
    d.ok, d.value = True, v
    d.detail = f"printed '{tv.cells[(rows[0], cols[0])].text}'"
    return d


def table_argmax(q, names, tl, d):
    wid, tv = _table_target(names, tl, d)
    if tv is None:
        return _fail(d, d.detail or "table not found")
    cols = tv.col_index(names[1])
    if len(cols) != 1:
        (d.missing if not cols else d.ambiguous).append(names[1])
        return _fail(d, "column header not found exactly once")
    idx = [r for r in range(len(tv.rows)) if r != tv.total_row]
    vals = [tv.value(r, cols[0]) for r in idx]
    if any(v is None for v in vals) or len(vals) < 2:
        return _fail(d, "column is not fully numeric")
    kind = _extreme(q)
    order = sorted(range(len(vals)), key=lambda i: (-vals[i] if kind == "max" else vals[i]))
    top, second = vals[order[0]], vals[order[1]]
    d.margin = abs(top - second) / max(abs(top), 1e-12)
    d.min_margin = d.th["table_min_rel_gap"]
    d.ok, d.value = True, " ".join(tv.rows[idx[order[0]]].text.split())
    d.detail = f"{kind} of {len(vals)} printed values, top-2 relative gap {d.margin:.1%}"
    return d


def table_count_above(q, names, tl, d):
    wid, tv = _table_target(names, tl, d)
    if tv is None:
        return _fail(d, d.detail or "table not found")
    cols = tv.col_index(names[1])
    m = re.search(r"greater than\s+(-?[\d,]*\.?\d+)", q)
    if len(cols) != 1 or not m:
        if len(cols) != 1:
            (d.missing if not cols else d.ambiguous).append(names[1])
        return _fail(d, "column header or threshold not found")
    thr = float(m.group(1).replace(",", ""))
    idx = [r for r in range(len(tv.rows)) if r != tv.total_row]
    vals = [tv.value(r, cols[0]) for r in idx]
    if any(v is None for v in vals):
        return _fail(d, "column is not fully numeric")
    rng = max(vals) - min(vals)
    d.margin = min(abs(v - thr) for v in vals) / rng if rng > 0 else 0.0
    d.min_margin = d.th["count_min_margin_frac"]
    d.ok, d.value = True, int(sum(1 for v in vals if v > thr))
    d.detail = f"{d.value} of {len(vals)} printed values exceed {thr:g}; nearest cell {d.margin:.1%} of the range away"
    return d


# --------------------------------------------------------------------------- bar probes
def _bars(names, tl, arr, d):
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return None
    d.widget_id, d.kind = wid, "pixel"
    bm = M.measure_bar_chart(arr, tl, wid)
    if bm is None or bm.problems or not bm.baseline_drawn:
        d.detail = f"bar chart not measurable: {None if bm is None else (bm.problems or 'baseline not drawn')}"
        return None
    return bm


def _bar_of(bm, cat, d):
    hits = [b for b in bm.bars if norm(b.category) == norm(cat)]
    if len(hits) != 1:
        (d.missing if not hits else d.ambiguous).append(cat)
        return None
    return hits[0]


def bar_read_value(q, names, tl, arr, d):
    bm = _bars(names, tl, arr, d)
    if bm is None:
        return _fail(d, d.detail or "bar chart title not found")
    b = _bar_of(bm, names[1], d)
    if b is None:
        return _fail(d, "category not found exactly once")
    d.ok, d.value = True, b.value
    d.detail = f"bar top at row {b.top}, height {b.height_px} px, reads {b.value:.1f}"
    return d


def bar_argmax(q, names, tl, arr, d):
    bm = _bars(names, tl, arr, d)
    if bm is None:
        return _fail(d, d.detail or "bar chart title not found")
    if len(bm.bars) < 3:
        return _fail(d, "fewer than 3 bars")
    kind = _extreme(q)
    order = sorted(range(len(bm.bars)), key=lambda i: (-bm.bars[i].height_px if kind == "max" else bm.bars[i].height_px))
    d.margin = float(abs(bm.bars[order[0]].height_px - bm.bars[order[1]].height_px))
    d.min_margin = d.th["min_gap_px"]
    d.ok, d.value = True, bm.bars[order[0]].category
    d.detail = f"{kind} bar {d.value!r}, top-2 gap {d.margin:.0f} px"
    return d


def bar_compare(q, names, tl, arr, d):
    bm = _bars(names, tl, arr, d)
    if bm is None:
        return _fail(d, d.detail or "bar chart title not found")
    a, b = _bar_of(bm, names[1], d), _bar_of(bm, names[2], d)
    if a is None or b is None:
        return _fail(d, "category not found exactly once")
    d.margin = float(abs(a.height_px - b.height_px))
    d.min_margin = d.th["min_gap_px"]
    d.ok, d.value = True, bool(a.height_px > b.height_px)
    d.detail = f"{names[1]!r} {a.height_px} px vs {names[2]!r} {b.height_px} px"
    return d


# --------------------------------------------------------------------------- line probes
def _line(names, tl, arr, d):
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return None
    d.widget_id, d.kind = wid, "pixel"
    lm = M.measure_line_chart(arr, tl, wid)
    if lm is None:
        d.detail = "line chart axis could not be calibrated"
        return None
    series = [s for s in lm.points if norm(s) == norm(names[1])]
    if len(series) != 1:
        (d.missing if not series else d.ambiguous).append(names[1])
        d.detail = "series name not found exactly once among the end labels"
        return None
    return lm, series[0]


HIDE_PX = 12.0  # a marker is only hidden if another series' marker covers it: its row is within ~12 px of that one


def line_peak(q, names, tl, arr, d):
    r = _line(names, tl, arr, d)
    if r is None:
        return _fail(d, d.detail or "line chart title not found")
    lm, s = r
    pts = lm.points[s]
    ys = [p.y if p is not None else None for p in pts]
    kind = _extreme(q)
    vis = [i for i, y in enumerate(ys) if y is not None]
    if len(vis) < 2:
        return _fail(d, "a marker of the series is hidden behind another series (cannot measure)")
    order = sorted(vis, key=lambda i: (ys[i] if kind == "max" else -ys[i]))  # smaller row = higher value
    best = order[0]
    margin = float(abs(ys[best] - ys[order[1]]))
    # A hidden marker (covered by another series' marker) cannot be the answer itself (the decisive marker must be
    # visible) but it must not be able to beat it: it lies within HIDE_PX of one of the covering markers.
    for h in (i for i, y in enumerate(ys) if y is None):
        rows = [o[h].y for n, o in lm.points.items() if n != s and o[h] is not None]
        if not rows:
            return _fail(d, "a marker of the series is hidden behind another series (cannot measure)")
        reach = (min(rows) - HIDE_PX) if kind == "max" else (max(rows) + HIDE_PX)  # most extreme row it could have
        gap = (reach - ys[best]) if kind == "max" else (ys[best] - reach)
        if gap < d.th["min_gap_px"]:
            return _fail(d, "a marker of the series that may decide the answer is hidden behind another series "
                            "(cannot measure)")
        margin = min(margin, gap)
    d.margin = margin
    d.min_margin = d.th["min_gap_px"]
    d.ok, d.value = True, lm.x_labels[best]
    d.detail = f"{kind} point of {s!r} at {d.value!r}, top-2 gap {margin:.0f} px"
    return d


def line_value_at(q, names, tl, arr, d):
    r = _line(names, tl, arr, d)
    if r is None:
        return _fail(d, d.detail or "line chart title not found")
    lm, s = r
    xs = [i for i, x in enumerate(lm.x_labels) if norm(x) == norm(names[2])]
    if len(xs) != 1:
        (d.missing if not xs else d.ambiguous).append(names[2])
        return _fail(d, "x label not found exactly once")
    p = lm.points[s][xs[0]]
    if p is None:
        return _fail(d, "marker hidden behind another series")
    others = [o[xs[0]] for n, o in lm.points.items() if n != s and o[xs[0]] is not None]
    d.margin = float(min((abs(p.y - o.y) for o in others), default=1e9))
    d.min_margin = 8.0
    d.ok, d.value = True, p.value
    d.detail = f"marker centre row {p.y:.1f} reads {p.value:.1f}"
    return d


def line_series_colour(q, names, tl, arr, d):
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return _fail(d, "line chart title not found")
    d.widget_id, d.kind = wid, "pixel"
    cols = M.end_label_colours(arr, tl, wid)
    hit = [n for n in cols if norm(n) == norm(names[1])]
    if len(hit) != 1:
        (d.missing if not hit else d.ambiguous).append(names[1])
        return _fail(d, "series end label not found exactly once")
    word, dist = M.series_colour_name(cols[hit[0]])
    d.ok, d.value = True, word
    d.detail = f"end label ink {cols[hit[0]]} -> {word} (distance {dist:.0f})"
    d.margin, d.min_margin = 60.0 - dist, 0.0
    return d


# --------------------------------------------------------------------------- status probes
def _status(names, tl, arr, meta, d):
    wid = _one_widget(tl, names[0], d)
    if wid is None:
        return None
    d.widget_id, d.kind = wid, "pixel"
    from . import _audit as A

    return A.status_rows(tl, arr, meta, wid)


def status_count(q, names, tl, arr, meta, d):
    rows = _status(names, tl, arr, meta, d)
    if rows is None:
        return _fail(d, "status panel title not found")
    word = next((w for w in _WORD_STATE if re.search(rf"\b{w}\b", q.casefold())), None)
    if word is None or any(r[2] is None for r in rows):
        return _fail(d, "colour word or a light not found")
    d.ok, d.value = True, int(sum(1 for r in rows if r[2] == _WORD_STATE[word]))
    d.detail = f"{d.value} of {len(rows)} lights classified {word} by pixel colour"
    return d


def status_colour_of(q, names, tl, arr, meta, d):
    rows = _status(names, tl, arr, meta, d)
    if rows is None:
        return _fail(d, "status panel title not found")
    hit = [r for r in rows if norm(r[0]) == norm(names[1])]
    if len(hit) != 1:
        (d.missing if not hit else d.ambiguous).append(names[1])
        return _fail(d, "status item not found exactly once")
    if hit[0][2] is None:
        return _fail(d, "light not found")
    d.ok, d.value = True, M.STATE_WORD[hit[0][2]]
    d.detail = f"light colour {hit[0][4]} -> {d.value}"
    return d


# --------------------------------------------------------------------------- dispatcher
def rederive(probe_type: str, question: str, meta: RenderMeta, arr: np.ndarray,
             tl: Optional[TextLayer] = None, th: Optional[dict] = None) -> Derived:
    """Re-derive the answer of a probe from the artifacts. Never raises.

    ``th`` overrides the unambiguity thresholds (``min_gap_px``, ``table_min_rel_gap``,
    ``count_min_margin_frac``); missing keys keep the standard-tier values."""
    tl = tl or TextLayer(meta)
    d = Derived(th={**DEFAULT_TH, **(th or {})})
    names = quoted_strings(question)
    need = {"read_kpi": 1, "table_lookup": 3, "table_argmax": 2, "table_count_above": 2, "bar_read_value": 2,
            "bar_argmax": 1, "bar_compare": 3, "line_peak": 2, "line_value_at": 3, "line_series_colour": 2,
            "status_count": 1, "status_colour_of": 2}
    if probe_type not in need:
        return _fail(d, f"unknown probe type {probe_type!r}")
    if len(names) < need[probe_type]:
        return _fail(d, f"question names {len(names)} quoted targets, expected {need[probe_type]}")
    try:
        if probe_type in ("read_kpi", "table_lookup", "table_argmax", "table_count_above"):
            d.kind = "text"
            return {"read_kpi": read_kpi, "table_lookup": table_lookup, "table_argmax": table_argmax,
                    "table_count_above": table_count_above}[probe_type](question, names, tl, d)
        if probe_type in ("bar_read_value", "bar_argmax", "bar_compare"):
            return {"bar_read_value": bar_read_value, "bar_argmax": bar_argmax,
                    "bar_compare": bar_compare}[probe_type](question, names, tl, arr, d)
        if probe_type in ("line_peak", "line_value_at", "line_series_colour"):
            return {"line_peak": line_peak, "line_value_at": line_value_at,
                    "line_series_colour": line_series_colour}[probe_type](question, names, tl, arr, d)
        return {"status_count": status_count, "status_colour_of": status_colour_of}[probe_type](
            question, names, tl, arr, meta, d)
    except Exception as e:  # noqa: BLE001 - reported as a failed derivation, never raised
        return _fail(d, f"re-derivation crashed: {type(e).__name__}: {e}")
