"""Probe templates: one question + deterministic answer + capability tags + difficulty each.

A template is ``fn(spec, rng, excluded_widget_ids, complexity) -> ProbeDraft | None``. It reads only
*drawn* values from ``spec`` (the spec that will be rendered for the task), never touches widgets in
``excluded_widget_ids`` (the fault-affected ones), and returns None when no unambiguous instance
exists (see ``truth`` for the guards). Templates marked ``needs_nolabels`` must be given the
label-hidden variant of the spec so bar values can only be read from geometry.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from dashguard.models import (
    AnswerKind,
    AnswerSpec,
    BarChart,
    KpiCard,
    LineChart,
    StatusPanel,
    TableWidget,
    fmt_number,
)
from dashguard.models import DashboardSpec
from dashguard.tiers import STANDARD, ProbeKnobs, get_tier

from . import _palette, truth

#: visual_dependence per template. The status ones are "mixed" (not "visual"): the printed value
#: and rule text let a text-only solver derive the light colour, so "visual" would be dishonest.
VISUAL_DEPENDENCE = {
    "read_kpi": "text",
    "table_lookup": "text",
    "table_argmax": "text",
    "table_count_above": "text",
    "bar_read_value": "visual",
    "bar_argmax": "visual",
    "bar_compare": "visual",
    "line_peak": "visual",
    "line_value_at": "visual",
    "line_series_colour": "visual",
    "status_count": "mixed",
    "status_colour_of": "mixed",
}


@dataclass
class ProbeDraft:
    probe_type: str
    question: str
    answer: AnswerSpec
    capabilities: list[str]
    difficulty: int
    visual_dependence: str
    widget_id: str
    meta: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _d(x: float) -> int:
    return int(min(5, max(1, truth.round_half_up(x))))


def _gap_term(gap_frac: float) -> float:
    return 1.5 if gap_frac < 0.12 else (0.7 if gap_frac < 0.20 else 0.0)


def _q(s: str) -> str:
    return f'"{s}"'


def _widgets(spec: DashboardSpec, cls, excluded: set[str]) -> list:
    """Non-blank widgets of a kind, not excluded, with a title that is unique in the spec."""
    titles = [w.title for w in spec.widgets]
    return [w for w in spec.widgets if isinstance(w, cls) and not w.blank and w.id not in excluded
            and titles.count(w.title) == 1]


def _shuffled(rng: np.random.Generator, xs: list) -> list:
    return [xs[i] for i in rng.permutation(len(xs))]


def _text_vectors(spec: DashboardSpec, exclude_id: str) -> list[list[tuple[float, int]]]:
    """Numeric vectors printed in other widgets (table rows/columns, shown bar labels)."""
    vecs: list[list[tuple[float, int]]] = []
    for w in spec.widgets:
        if w.id == exclude_id or w.blank:
            continue
        if isinstance(w, TableWidget):
            grid = [[(truth.parse_number(c), truth.decimals_of(c)) for c in row] for row in w.cells]
            vecs.extend([[(v, d) for v, d in row if v is not None] for row in grid])
            for c in range(len(w.columns)):
                vecs.append([(row[c][0], row[c][1]) for row in grid if c < len(row) and row[c][0] is not None])
        elif isinstance(w, BarChart) and w.show_value_labels:
            vec = [(truth.parse_number(t), truth.decimals_of(t)) for t in w.printed_labels]
            vecs.append([(v, d) for v, d in vec if v is not None])
    return vecs


def leaks_via_text(spec: DashboardSpec, widget_id: str, values: list[float]) -> bool:
    """True if at least half of ``values`` (min 2) are printed in one vector of another widget, so
    a text-only solver could answer a geometry question from the other panel."""
    need = max(2, math.ceil(len(values) / 2))
    for vec in _text_vectors(spec, widget_id):
        hit = sum(1 for v in values if any(abs(v - x) <= 0.5 * 10.0 ** (-d) + 1e-9 for x, d in vec))
        if hit >= need:
            return True
    return False


def _prefer_interior(items: list, idx_n) -> list:
    """Soft de-biasing: bar charts are often sorted and lines often trend, so the maximum sits at an
    end. Keep only items whose answer index is interior when any exist (``idx_n(item) -> (idx, n)``)."""
    interior = [x for x in items if 0 < idx_n(x)[0] < idx_n(x)[1] - 1]
    return interior or items


def _prefer_clean(items: list, leaky: Callable[[object], bool]) -> tuple[list, bool]:
    clean = [x for x in items if not leaky(x)]
    return (clean, False) if clean else (items, True)


def _pk(tier: str) -> ProbeKnobs:
    return get_tier(tier).probes


def _prefer_tight(items: list, gap_of, limit) -> list:
    """Hard tier: keep the instances whose top-2 gap is below ``limit`` when any exist (``limit`` None = off)."""
    if limit is None:
        return items
    tight = [x for x in items if gap_of(x) < limit]
    return tight or items


def _vis(name: str, leak: bool) -> str:
    base = VISUAL_DEPENDENCE[name]
    return "mixed" if leak and base == "visual" else base


def _number(v: float, tol: float, unit: str) -> AnswerSpec:
    return AnswerSpec(kind=AnswerKind.NUMBER, value=round(float(v), 6), tolerance_abs=float(tol), unit_hint=unit)


def _exact_tol(decimals: int) -> float:
    """Exact at printed precision: a tenth of the last printed digit."""
    return 10.0 ** (-(decimals + 1))


def _unit_phrase(unit: str) -> str:
    return f" (in {unit})" if unit else ""


# --------------------------------------------------------------------------- #
# text-readable templates
# --------------------------------------------------------------------------- #
def read_kpi(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    ws = [w for w in _widgets(spec, KpiCard, excluded) if truth.kpi_value(w) is not None]
    if not ws:
        return None
    w = ws[int(rng.integers(len(ws)))]
    v = truth.kpi_value(w)
    dec = truth.decimals_of(w.printed_text)
    q = (f"In the KPI card titled {_q(w.title)}, what number is printed as its main value? "
         "Answer with the number only (no units, no thousands separators).")
    return ProbeDraft("read_kpi", q, _number(v, _exact_tol(dec), w.unit), ["text_reading"],
                      _d(1 + 0.5 * (complexity - 1)), _vis("read_kpi", False), w.id,
                      {"widget_title": w.title, "printed_text": w.printed_text})


def _tables(spec, excluded) -> list[TableWidget]:
    out = []
    for w in _widgets(spec, TableWidget, excluded):
        if truth.all_unique(w.row_labels) and truth.all_unique(w.columns) and w.cells:
            out.append(w)
    return out


def table_lookup(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    for w in _shuffled(rng, _tables(spec, excluded)):
        cells = [(r, c) for r in range(len(w.row_labels)) for c in range(len(w.columns))
                 if truth.table_cell(w, r, c) is not None]
        if not cells:
            continue
        r, c = cells[int(rng.integers(len(cells)))]
        v = truth.table_cell(w, r, c)
        text = w.cells[r][c]
        q = (f"In the table titled {_q(w.title)}, what value is shown in the row {_q(w.row_labels[r])} "
             f"under the column {_q(w.columns[c])}? Answer with the number only (no units, no thousands separators).")
        diff = 1 + (1 if len(cells) >= 24 else 0) + 0.5 * (complexity - 1)
        return ProbeDraft("table_lookup", q, _number(v, _exact_tol(truth.decimals_of(text)), ""),
                          ["table_lookup", "text_reading"], _d(diff), _vis("table_lookup", False), w.id,
                          {"widget_title": w.title, "row": w.row_labels[r], "column": w.columns[c], "cell_text": text})
    return None


def table_argmax(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    """Highest or lowest row of a column (kind chosen at random so a sorted table has no fixed answer slot)."""
    opts = []
    for w in _tables(spec, excluded):
        if len(truth.data_rows(w)) < 3:
            continue
        for c in range(len(w.columns)):
            col = truth.table_column(w, c)
            if col is None:
                continue
            for kind in ("max", "min"):
                i = truth.table_argmax(col, min_rel_gap=_pk(tier).table_min_rel_gap, kind=kind)
                if i is not None:
                    opts.append((w, c, col, kind, i))
    if not opts:
        return None
    opts = _prefer_interior(opts, lambda o: (o[4], len(o[2])))
    w, c, col, kind, i = opts[int(rng.integers(len(opts)))]
    labels = [w.row_labels[r] for r in truth.data_rows(w)]
    srt = sorted(col, reverse=(kind == "max"))
    rel_gap = abs(srt[0] - srt[1]) / max(abs(srt[0]), 1e-12)
    word = "highest" if kind == "max" else "lowest"
    q = (f"In the table titled {_q(w.title)}, which row has the {word} value in the column {_q(w.columns[c])}"
         + (" (ignore the total row)?" if w.total_row else "?"))
    diff = 2 + (1 if rel_gap < 0.06 else 0) + (0.5 if len(col) >= 6 else 0)
    return ProbeDraft("table_argmax", q,
                      AnswerSpec(kind=AnswerKind.CHOICE, value=labels[i], options=labels),
                      ["table_lookup", "comparison"], _d(diff), _vis("table_argmax", False), w.id,
                      {"widget_title": w.title, "column": w.columns[c], "rel_gap": rel_gap, "extreme": kind})


def table_count_above(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    opts = []
    for w in _tables(spec, excluded):
        if len(truth.data_rows(w)) < 4:
            continue
        for c in range(len(w.columns)):
            col = truth.table_column(w, c)
            if col is not None and len(set(col)) >= 3:
                opts.append((w, c, col))
    for w, c, col in _shuffled(rng, opts):
        dec = max(truth.decimals_of(w.cells[r][c]) for r in truth.data_rows(w))
        rng_c = max(col) - min(col)
        srt = sorted(set(col), reverse=True)
        gaps = [(k, srt[k - 1] - srt[k]) for k in range(1, len(srt))]
        mf = _pk(tier).count_margin_frac
        ok = [k for k, g in gaps if g >= 2 * mf * rng_c and g > 0]
        if not ok:
            continue
        k = ok[int(rng.integers(len(ok)))]
        mid = (srt[k - 1] + srt[k]) / 2
        thr = None
        for d in (dec, dec + 1, dec + 2):
            cand = round(mid, d)
            if truth.count_above(col, cand, mf * rng_c) is not None:
                thr, thr_dec = cand, d
                break
        if thr is None:
            continue
        n = truth.count_above(col, thr, mf * rng_c)
        q = (f"In the table titled {_q(w.title)}, how many rows have a value greater than "
             f"{fmt_number(thr, thr_dec)} in the column {_q(w.columns[c])}"
             + (" (do not count the total row)?" if w.total_row else "?")
             + " Answer with a whole number.")
        diff = 3 + (0.5 if len(col) >= 6 else 0) + 0.5 * (complexity >= 3)
        return ProbeDraft("table_count_above", q,
                          AnswerSpec(kind=AnswerKind.COUNT, value=int(n), tolerance_abs=0.0),
                          ["table_lookup", "counting", "comparison"], _d(diff), _vis("table_count_above", False),
                          w.id, {"widget_title": w.title, "column": w.columns[c], "threshold": thr})
    return None


# --------------------------------------------------------------------------- #
# bar chart templates (labels hidden)
# --------------------------------------------------------------------------- #
def _bars(spec, excluded, min_bars: int = 2) -> list[BarChart]:
    return [w for w in _widgets(spec, BarChart, excluded)
            if len(w.categories) >= min_bars and truth.all_unique(w.categories)
            and len(w.drawn_values) == len(w.categories) and w.y_max > 0 and not w.show_value_labels]


def _bar_leaky(spec):
    return lambda w: leaks_via_text(spec, w.id, list(w.drawn_values))


def bar_read_value(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    pool, leak = _prefer_clean(_bars(spec, excluded), _bar_leaky(spec))
    for w in _shuffled(rng, pool):
        idx = [i for i, v in enumerate(w.drawn_values) if v >= 0.10 * w.y_max]
        if not idx:
            continue
        i = idx[int(rng.integers(len(idx)))]
        v, rng_y = w.drawn_values[i], w.y_max
        diff = 2.5 + (0.5 if len(idx) >= 7 else 0) + (0.5 if complexity >= 2 else 0) \
            + (0.5 if truth.near_tick(v, w.y_ticks, rng_y) > 0.04 else 0)
        axis = "horizontal" if w.horizontal else "vertical"
        q = (f"The bar chart titled {_q(w.title)} shows no value labels. Using its {axis} value axis and gridlines, "
             f"estimate the value of the bar for {_q(w.categories[i])}. Answer with a number{_unit_phrase(w.unit)}.")
        return ProbeDraft("bar_read_value", q, _number(v, _pk(tier).tolerance_frac * rng_y, w.unit),
                          ["bar_height_estimation"], _d(diff), _vis("bar_read_value", leak), w.id,
                          {"widget_title": w.title, "category": w.categories[i], "index": i, "leak": leak})
    return None


def bar_argmax(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    """Tallest or shortest bar (kind chosen at random: bar charts are often sorted, so a fixed question
    would make "first category" a winning shortcut)."""
    pool, leak = _prefer_clean(_bars(spec, excluded, 3), _bar_leaky(spec))
    cands = []
    for w in pool:
        for kind in ("max", "min"):
            i = truth.bar_argmax(w.drawn_values, w.y_max, _pk(tier).min_gap_frac, kind=kind)
            if i is not None:
                cands.append((w, kind, i))
    if not cands:
        return None
    cands = _prefer_tight(cands, lambda c: truth.top_gap_frac(c[0].drawn_values, c[0].y_max, c[1]),
                          _pk(tier).prefer_tight_gap_frac)
    cands = _prefer_interior(cands, lambda c: (c[2], len(c[0].categories)))
    w, kind, i = cands[int(rng.integers(len(cands)))]
    gap = truth.top_gap_frac(w.drawn_values, w.y_max, kind)
    word = "shortest" if kind == "min" else ("longest" if w.horizontal else "tallest")
    q = f"In the bar chart titled {_q(w.title)}, which category has the {word} bar?"
    diff = 2 + _gap_term(gap) + (0.5 if len(w.categories) >= 7 else 0) + (0.5 if complexity >= 3 else 0)
    return ProbeDraft("bar_argmax", q, AnswerSpec(kind=AnswerKind.CHOICE, value=w.categories[i],
                                                  options=list(w.categories)),
                      ["comparison", "bar_height_estimation"], _d(diff), _vis("bar_argmax", leak), w.id,
                      {"widget_title": w.title, "gap_frac": gap, "leak": leak, "extreme": kind})


def bar_compare(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    pool, leak = _prefer_clean(_bars(spec, excluded, 2), _bar_leaky(spec))
    for w in _shuffled(rng, pool):
        n, vals = len(w.categories), w.drawn_values
        pk = _pk(tier)
        min_gap = pk.min_gap_frac * 1.05 * w.y_max
        pairs = [(i, j) for i in range(n) for j in range(i + 1, n) if abs(vals[i] - vals[j]) >= min_gap]
        if not pairs:
            continue
        target = float(rng.uniform(pk.min_gap_frac if tier != STANDARD else 0.08, pk.compare_gap_max_frac))
        i, j = min(pairs, key=lambda p: (abs(abs(vals[p[0]] - vals[p[1]]) / w.y_max - target), p))
        if rng.random() < 0.5:
            i, j = j, i
        truth_val = truth.bar_compare(vals[i], vals[j], w.y_max, pk.min_gap_frac)
        if truth_val is None:  # pragma: no cover - pairs already satisfy the guard
            continue
        gap = abs(vals[i] - vals[j]) / w.y_max
        word = "longer" if w.horizontal else "taller"
        q = (f"In the bar chart titled {_q(w.title)}, is the bar for {_q(w.categories[i])} {word} than the bar "
             f"for {_q(w.categories[j])}? Answer true or false.")
        diff = 2 + _gap_term(gap) + (0.5 if complexity >= 3 else 0)
        return ProbeDraft("bar_compare", q, AnswerSpec(kind=AnswerKind.BOOL, value=bool(truth_val)),
                          ["comparison", "bar_height_estimation"], _d(diff), _vis("bar_compare", leak), w.id,
                          {"widget_title": w.title, "a": w.categories[i], "b": w.categories[j],
                           "gap_frac": gap, "leak": leak})
    return None


# --------------------------------------------------------------------------- #
# line chart templates
# --------------------------------------------------------------------------- #
def _lines(spec, excluded) -> list[LineChart]:
    out = []
    for w in _widgets(spec, LineChart, excluded):
        names = [s.name for s in w.series]
        if (len(w.series) >= 2 and truth.all_unique(names) and truth.all_unique(w.x_labels)
                and w.y_max > w.y_min and all(len(s.drawn_values) == len(w.x_labels) for s in w.series)):
            out.append(w)
    return out


def _line_leaky(spec):
    return lambda w: any(leaks_via_text(spec, w.id, list(s.drawn_values)) for s in w.series)


def line_peak(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    """x label of the highest or lowest point of a named series (kind random, see ``bar_argmax``)."""
    pool, leak = _prefer_clean(_lines(spec, excluded), _line_leaky(spec))
    cands = []
    for w in pool:
        for s in w.series:
            for kind in ("max", "min"):
                i = truth.line_peak(s.drawn_values, w.y_max - w.y_min, _pk(tier).min_gap_frac, kind=kind)
                if i is None:
                    continue
                # the decisive marker must not sit under another series' marker (occlusion): the
                # validator found such a task (seed 880370) whose answer point was not visible
                sep = truth.MIN_SEPARATION_FRAC * (w.y_max - w.y_min)
                if all(abs(s.drawn_values[i] - o.drawn_values[i]) >= sep for o in w.series if o is not s):
                    cands.append((w, s, kind, i))
    if not cands:
        return None
    cands = _prefer_tight(cands, lambda c: truth.top_gap_frac(c[1].drawn_values, c[0].y_max - c[0].y_min, c[2]),
                          _pk(tier).prefer_tight_gap_frac)
    cands = _prefer_interior(cands, lambda c: (c[3], len(c[0].x_labels)))
    w, s, kind, i = cands[int(rng.integers(len(cands)))]
    gap = truth.top_gap_frac(s.drawn_values, w.y_max - w.y_min, kind)
    word = "highest" if kind == "max" else "lowest"
    q = (f"In the line chart titled {_q(w.title)}, at which x-axis label does the series {_q(s.name)} "
         f"reach its {word} value?")
    diff = 2.5 + _gap_term(gap) + (0.5 if len(w.series) >= 3 else 0) + (0.5 if len(w.x_labels) >= 10 else 0)
    return ProbeDraft("line_peak", q, AnswerSpec(kind=AnswerKind.CHOICE, value=w.x_labels[i],
                                                 options=list(w.x_labels)),
                      ["line_trend_reading"], _d(diff), _vis("line_peak", leak), w.id,
                      {"widget_title": w.title, "series": s.name, "gap_frac": gap, "leak": leak,
                       "extreme": kind, "peak_index": i})


def line_value_at(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    pool, leak = _prefer_clean(_lines(spec, excluded), _line_leaky(spec))
    for w in _shuffled(rng, pool):
        rng_y = w.y_max - w.y_min
        opts = []
        for s in w.series:
            for i in range(len(w.x_labels)):
                others = [o.drawn_values[i] for o in w.series if o is not s]
                if all(abs(s.drawn_values[i] - ov) >= truth.MIN_SEPARATION_FRAC * rng_y for ov in others):
                    opts.append((s, i))
        if not opts:
            continue
        s, i = opts[int(rng.integers(len(opts)))]
        v = s.drawn_values[i]
        q = (f"In the line chart titled {_q(w.title)}, estimate the value of the series {_q(s.name)} at the "
             f"x-axis label {_q(w.x_labels[i])}. Answer with a number{_unit_phrase(w.unit)}.")
        diff = 3.5 + (0.5 if len(w.series) >= 3 else 0)
        return ProbeDraft("line_value_at", q, _number(v, _pk(tier).tolerance_frac * rng_y, w.unit),
                          ["line_trend_reading"], _d(diff), _vis("line_value_at", leak), w.id,
                          {"widget_title": w.title, "series": s.name, "x_label": w.x_labels[i], "leak": leak})
    return None


def line_series_colour(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    theme = spec.theme.name
    options = _palette.color_options(theme)
    cands = []
    for w in _lines(spec, excluded):
        keys = [s.color_key for s in w.series]
        if w.end_labels and truth.all_unique(keys):
            cands.extend((w, s) for s in w.series if _palette.color_name(theme, s.color_key) in options)
    if not cands:
        return None
    w, s = cands[int(rng.integers(len(cands)))]
    ans = _palette.color_name(theme, s.color_key)
    q = (f"The line chart titled {_q(w.title)} prints each series name at the right end of its line, in the "
         f"same colour as that line. What colour is the line of the series {_q(s.name)}?")
    diff = 2 + (0.5 if len(w.series) >= 3 else 0) + (0.5 if complexity >= 3 else 0)
    return ProbeDraft("line_series_colour", q, AnswerSpec(kind=AnswerKind.CHOICE, value=ans, options=options),
                      ["legend_colour_mapping"], _d(diff), _vis("line_series_colour", False), w.id,
                      {"widget_title": w.title, "series": s.name, "color_key": s.color_key})


# --------------------------------------------------------------------------- #
# status panel templates
# --------------------------------------------------------------------------- #
def _panels(spec, excluded, min_items: int = 3) -> list[StatusPanel]:
    return [w for w in _widgets(spec, StatusPanel, excluded)
            if len(w.items) >= min_items and truth.all_unique([i.name for i in w.items])]


_STATE_WEIGHT = {"alert": 0.5, "warn": 0.3, "ok": 0.2}


def _pick_state(rng, present: list[str]) -> str:
    w = np.array([_STATE_WEIGHT[s] for s in present])
    return present[int(rng.choice(len(present), p=w / w.sum()))]


def status_count(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    pool = _panels(spec, excluded)
    if not pool:
        return None
    w = pool[int(rng.integers(len(pool)))]
    present = [s for s in _palette.STATUS_STATES if truth.status_count(w.items, s) >= 1]
    state = _pick_state(rng, present)
    n = truth.status_count(w.items, state)
    colour = _palette.status_color_name(state)
    q = (f"In the status panel titled {_q(w.title)}, how many of the status lights are {colour}? "
         "Answer with a whole number.")
    diff = 2 + (0.5 if len(w.items) >= 6 else 0) + (0.5 if n >= 3 else 0) + (0.5 if complexity >= 3 else 0)
    return ProbeDraft("status_count", q, AnswerSpec(kind=AnswerKind.COUNT, value=int(n), tolerance_abs=0.0),
                      ["status_colour_reading", "counting"], _d(diff), _vis("status_count", False), w.id,
                      {"widget_title": w.title, "state": state, "colour": colour, "text_derivable": True})


def status_colour_of(spec, rng, excluded, complexity, tier: str = STANDARD) -> Optional[ProbeDraft]:
    pool = _panels(spec, excluded, 2)
    if not pool:
        return None
    w = pool[int(rng.integers(len(pool)))]
    present = [s for s in _palette.STATUS_STATES if truth.status_count(w.items, s) >= 1]
    state = present[int(rng.integers(len(present)))]  # uniform over states: balanced answers
    items = [it for it in w.items if it.drawn_state == state]
    item = items[int(rng.integers(len(items)))]
    ans = _palette.status_color_name(truth.status_state_of(w.items, item.name))
    q = f"In the status panel titled {_q(w.title)}, what colour is the status light next to {_q(item.name)}?"
    diff = 1 + (0.5 if len(w.items) >= 6 else 0) + (0.5 if complexity >= 3 else 0)
    return ProbeDraft("status_colour_of", q, AnswerSpec(kind=AnswerKind.CHOICE, value=ans,
                                                        options=_palette.status_options()),
                      ["status_colour_reading"], _d(diff), _vis("status_colour_of", False), w.id,
                      {"widget_title": w.title, "item": item.name, "state": state, "text_derivable": True})


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ProbeTemplate:
    name: str
    needs_nolabels: bool
    fn: Callable


TEMPLATES: list[ProbeTemplate] = [
    ProbeTemplate("read_kpi", False, read_kpi),
    ProbeTemplate("table_lookup", False, table_lookup),
    ProbeTemplate("table_argmax", False, table_argmax),
    ProbeTemplate("table_count_above", False, table_count_above),
    ProbeTemplate("bar_read_value", True, bar_read_value),
    ProbeTemplate("bar_argmax", True, bar_argmax),
    ProbeTemplate("bar_compare", True, bar_compare),
    ProbeTemplate("line_peak", False, line_peak),
    ProbeTemplate("line_value_at", False, line_value_at),
    ProbeTemplate("line_series_colour", False, line_series_colour),
    ProbeTemplate("status_count", False, status_count),
    ProbeTemplate("status_colour_of", False, status_colour_of),
]
PROBE_TYPES = [t.name for t in TEMPLATES]
