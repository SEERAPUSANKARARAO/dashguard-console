"""Clean DashboardSpec generator (``generate_spec``) and the irrelevant-change twin (``restyle``).

Data model of one dashboard (all numbers are exact integer sums, formatted from the true value):

* metric A (additive, e.g. total production) is broken down by the bar chart (dimension 1) and by the
  table (dimension 2); both sum exactly to the KPI value  -> redundancy group A (KPI, table total cell,
  bar annotation).
* metric B (additive, smaller, e.g. scrap) is a table column and the line chart (series = partition,
  e.g. shifts, over time; all points sum to the total) -> redundancy group B (KPI, table total cell,
  line annotation), generated at complexity >= 2 when a second KPI is present.
* the table optionally has a rate column (B / A in %, consistent per row and in the total row) and an
  extra additive column; the status panel is an independent thresholded metric.
Randomness: one independent numpy stream per concern, derived from ``seed``.
"""
from __future__ import annotations

import math
import zlib
from typing import Any

import numpy as np

from dashguard.models import (
    DOMAINS, THEME_NAMES, BarChart, DashboardSpec, GridPos, KpiCard, LegendEntry, LineChart,
    LineSeries, Metric, RedundancyGroup, Representation, StatusItem, StatusPanel, TableWidget, Theme, apply_rep,
    derive_state, fmt_number,
)

from . import datagen as dg
from dashguard.tiers import STANDARD, TIERS, get_tier

from .catalogue import CATALOGUE, Dim, Pair, StatusMetric
from .layout import LayoutError, Rect, plan_layout, status_item_cap, table_body_cap

TITLE_MAX = 36

# complexity -> (inclusive) ranges (the standard tier's density table, see dashguard/tiers.py)
CPLX: dict[int, dict[str, tuple[int, int]]] = TIERS[STANDARD].density.ranges


def _ri(rng: np.random.Generator, lo_hi: tuple[int, int]) -> int:
    return int(rng.integers(lo_hi[0], lo_hi[1] + 1))


def _pick_subset(rng: np.random.Generator, names: tuple[str, ...], n: int) -> list[str]:
    idx = sorted(rng.choice(len(names), size=n, replace=False).tolist())
    return [names[i] for i in idx]


def _grid(rect: Rect) -> GridPos:
    return GridPos(row=rect[0], col=rect[1], row_span=rect[2], col_span=rect[3])


# --------------------------------------------------------------------------- #
# Roles (which widgets a dashboard has)
# --------------------------------------------------------------------------- #
def _roles(complexity: int, rng: np.random.Generator, p_extra: float = 0.6) -> list[tuple[str, str, bool]]:
    """``(role, kind, optional)``; optional roles are dropped if no layout fits."""
    if complexity == 1:
        roles = [("kpi_a", "kpi", False), ("bar_a", "bar", False), ("table", "table", False)]
        if rng.random() < 0.55:
            roles.append(("line", "line", True) if rng.random() < 0.5 else ("status", "status", True))
    elif complexity == 2:
        two_groups = rng.random() < 0.6
        roles = [("kpi_a", "kpi", False), ("bar_a", "bar", False), ("line", "line", False),
                 ("status", "status", False), ("table", "table", False)]
        if two_groups:
            roles.append(("kpi_b", "kpi", False))
        elif rng.random() < 0.5:
            roles.append(("kpi_x", "kpi", True))
    else:
        roles = [("kpi_a", "kpi", False), ("kpi_b", "kpi", False), ("kpi_x", "kpi", False),
                 ("bar_a", "bar", False), ("line", "line", False), ("status", "status", False),
                 ("table", "table", False)]
        if rng.random() < p_extra:
            roles.append(("bar_b", "bar", True) if rng.random() < 0.5 else ("kpi_y", "kpi", True))
    return roles


# --------------------------------------------------------------------------- #
# Widget builders
# --------------------------------------------------------------------------- #
def _delta(rng: np.random.Generator, unit_word: str) -> str | None:
    if rng.random() < 0.15:
        return None
    pct = round(float(rng.uniform(0.4, 9.5)), 1)
    return f"{'+' if rng.random() < 0.55 else '-'}{pct:.1f}% vs prior {unit_word}"


def _kpi(wid: str, title: str, rect: Rect, metric_id: str, value: float, unit: str, caption: str,
         dec: int, delta: str | None) -> KpiCard:
    return KpiCard(id=wid, title=title, grid=_grid(rect), metric_id=metric_id, value=float(value),
                   unit=unit, printed_text=fmt_number(value, dec), caption=caption, delta_text=delta,
                   ext={"decimals": dec})


def _build_table(rng: np.random.Generator, wid: str, title: str, rect: Rect, pair: Pair, dim: Dim,
                 n_rows: int, kinds: list[str], extra, n_cells: int) -> tuple[TableWidget, int, int, int, int]:
    """Returns ``(table, total_A, total_B, col_A, col_B)``; the total row index is ``n_rows``."""
    names = _pick_subset(rng, dim.names, n_rows)
    by_value = rng.random() < 0.4
    base_rate = float(rng.uniform(pair.rate_lo, pair.rate_hi))
    ta = int(round(math.exp(rng.uniform(math.log(pair.a_lo), math.log(pair.a_hi)))))
    ta = max(ta, int(math.ceil(25 * n_cells * 100 / base_rate)))  # B must fill the line chart sensibly
    a_rows = dg.skewed_parts(rng, ta, n_rows, sigma=0.45, min_gap=0.05, descending=by_value)
    for _ in range(40):  # unique B and rate values per column: argmax questions stay unambiguous
        rates = np.clip(base_rate * rng.lognormal(0.0, 0.25, n_rows), 0.5 * pair.rate_lo, 1.6 * pair.rate_hi)
        b_rows = [max(1, int(round(a * float(r) / 100))) for a, r in zip(a_rows, rates)]
        rate_vals = [round(100 * b / a, 1) for a, b in zip(a_rows, b_rows)]
        if len(set(b_rows)) == n_rows and len(set(rate_vals)) == n_rows:
            break
    tb = sum(b_rows)

    cols: list[dict[str, Any]] = []
    for k in kinds:
        if k == "A":
            cols.append(dict(h=pair.a_col, vals=[float(v) for v in a_rows], dec=0, agg="sum"))
        elif k == "B":
            cols.append(dict(h=pair.b_col, vals=[float(v) for v in b_rows], dec=0, agg="sum"))
        elif k == "X":
            xs = dg.skewed_parts(rng, int(rng.integers(extra.lo, extra.hi + 1)) * n_rows, n_rows, 0.4, 0.02)
            cols.append(dict(h=extra.col, vals=[float(v) for v in xs], dec=0, agg="sum"))
    ia, ib = kinds.index("A"), kinds.index("B")
    if "R" in kinds:
        ir = kinds.index("R")
        cols.insert(ir, dict(h=pair.rate_col, vals=rate_vals, dec=1, agg=f"ratio:{ib}:{ia}:100"))
    totals = [round(100 * tb / ta, 1) if c["agg"].startswith("ratio") else float(sum(c["vals"]))
              for c in cols]
    rows = names + ["Total"]
    cells, values = [], []
    for r in range(n_rows + 1):
        vals_r = [c["vals"][r] if r < n_rows else totals[j] for j, c in enumerate(cols)]
        values.append([float(v) for v in vals_r])
        cells.append([fmt_number(v, cols[j]["dec"]) for j, v in enumerate(vals_r)])
    w = TableWidget(
        id=wid, title=title, grid=_grid(rect), columns=[c["h"] for c in cols], row_labels=rows,
        cells=cells, cell_values=values, total_row=True,
        ext={"col_agg": [c["agg"] for c in cols], "col_decimals": [c["dec"] for c in cols],
             "metric_ids": [pair.a_id, pair.b_id]})
    return w, ta, tb, ia, ib


def _build_bar(rng: np.random.Generator, wid: str, title: str, rect: Rect, dim: Dim, n: int, total: int,
               y_label: str, unit: str, metric_id: str) -> BarChart:
    names = _pick_subset(rng, dim.names, n)
    vals = dg.skewed_parts(rng, total, n, sigma=0.5, min_gap=0.04, descending=rng.random() < 0.5)
    y_max, ticks = dg.nice_axis(float(max(vals)))
    return BarChart(
        id=wid, title=title, grid=_grid(rect), categories=names,
        drawn_values=[float(v) for v in vals], printed_labels=[fmt_number(v, 0) for v in vals],
        show_value_labels=True, label_decimals=0, y_label=y_label, unit=unit, y_max=y_max, y_ticks=ticks,
        horizontal=False, metric_id=metric_id, annotation_text=None,
        color_key=f"s{int(rng.integers(1, 5))}", ext={"total_metric": metric_id})


def _build_line(rng: np.random.Generator, wid: str, title: str, rect: Rect, dim: Dim, n_series: int,
                x_labels: list[str], total: int, y_label: str, unit: str, metric_id: str,
                period_hint: float) -> LineChart:
    idx = sorted(rng.choice(len(dim.names), size=n_series, replace=False).tolist())
    names = [dim.names[i] for i in idx]
    prior = [dim.weights[i] for i in idx] if dim.weights else None
    m = dg.time_matrix(rng, total, n_series, len(x_labels), period_hint, prior)
    keys = [f"s{k + 1}" for k in rng.permutation(4).tolist()[:n_series]]
    series = [LineSeries(name=names[i], color_key=keys[i], drawn_values=[float(v) for v in m[i]])
              for i in range(n_series)]
    y_max, ticks = dg.nice_axis(float(m.max()))
    return LineChart(
        id=wid, title=title, grid=_grid(rect), x_labels=list(x_labels), series=series,
        legend=[LegendEntry(name=s.name, color_key=s.color_key) for s in series], end_labels=True,
        y_label=y_label, unit=unit, y_min=0.0, y_max=y_max, y_ticks=ticks, annotation_text=None,
        metric_id=metric_id, ext={"total_metric": metric_id})


def _borderline_value(rng: np.random.Generator, sm: StatusMetric, state: str, margin_abs: float,
                      margin_rel: float) -> float | None:
    """Hard tier: a value of ``state`` that sits just inside the band, next to one of its printed thresholds.

    The distance to the threshold is ``margin_abs`` (two printed steps at one decimal) up to
    ``margin_abs + margin_rel * |threshold|``, always on the ``state`` side, so the printed rule still
    decides the colour unambiguously."""
    hw = sm.higher_is_worse
    edges = {  # state -> [(threshold, side)], side +1 = above the threshold, -1 = below
        "ok": [(sm.warn, -1 if hw else 1)],
        "warn": [(sm.warn, 1 if hw else -1), (sm.alert, -1 if hw else 1)],
        "alert": [(sm.alert, 1 if hw else -1)],
    }[state]
    thr, side = edges[int(rng.integers(len(edges)))]
    delta = round(float(rng.uniform(margin_abs, margin_abs + margin_rel * abs(thr))), 1)
    delta = max(delta, round(margin_abs, 1))
    return round(thr + side * delta, 1)


def _build_status(rng: np.random.Generator, wid: str, title: str, rect: Rect, dim: Dim, n: int,
                  sm: StatusMetric, margin: tuple[float, float] | None = None) -> StatusPanel:
    names = _pick_subset(rng, dim.names, n)
    states = ["ok", "warn", "alert"] if (n >= 4 or rng.random() < 0.5) else ["ok", str(rng.choice(["warn", "alert"]))]
    while len(states) < n:
        states.append(str(rng.choice(["ok", "warn", "alert"], p=[0.45, 0.3, 0.25])))
    states = [states[i] for i in rng.permutation(n).tolist()]
    bands = {"ok": sm.ok, "warn": sm.warn_band, "alert": sm.alert_band}
    items = []
    for name, st in zip(names, states):
        for _ in range(50):
            v = round(float(rng.uniform(*bands[st])), 1)
            if margin is not None:  # hard tier: borderline value (consumes the stream only in the hard tier)
                v = _borderline_value(rng, sm, st, *margin)
            item = StatusItem(name=name, value=v, unit=sm.unit, threshold_warn=sm.warn,
                              threshold_alert=sm.alert, higher_is_worse=sm.higher_is_worse,
                              true_state=st, drawn_state=st)
            if derive_state(item) == st and v not in (sm.warn, sm.alert):
                break
        items.append(item)
    w, a, u = f"{sm.warn:g}", f"{sm.alert:g}", sm.suffix
    if sm.higher_is_worse:
        rule = f"green OK < {w}{u} | amber WARN {w}-{a}{u} | red ALERT > {a}{u}"
    else:
        rule = f"green OK > {w}{u} | amber WARN {a}-{w}{u} | red ALERT < {a}{u}"
    return StatusPanel(id=wid, title=title, grid=_grid(rect), items=items, rule_text=rule,
                       ext={"metric": sm.id, "decimals": 1})


# --------------------------------------------------------------------------- #
# Titles
# --------------------------------------------------------------------------- #
def _fit(candidates: list[str], used: set[str]) -> str:
    for c in candidates:
        if len(c) <= TITLE_MAX and c not in used:
            return c
    base = candidates[0][: TITLE_MAX - 3].rstrip()
    k = 2
    while f"{base} {k}" in used:
        k += 1
    return f"{base} {k}"


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def generate_spec(seed: int, domain: str | None = None, complexity: int = 2,
                  theme: str | None = None, tier: str = STANDARD) -> DashboardSpec:
    """Generate a clean, internally consistent dashboard spec (see module docstring).

    ``tier="hard"`` (see ``dashguard/tiers.py``) makes complexity-3 dashboards denser (8 widgets, 8 categories,
    4 series, longer tables) and puts every status value next to its printed threshold; other
    complexities and the standard tier are unchanged."""
    seed = int(seed)
    tr = get_tier(tier)
    if complexity not in CPLX:
        raise ValueError(f"complexity must be 1, 2 or 3, got {complexity!r}")
    if domain is None:
        domain = DOMAINS[int(dg.sub_rng(seed, "domain").integers(len(DOMAINS)))]
    elif domain not in DOMAINS:
        raise ValueError(f"unknown domain {domain!r}")
    th_rng = dg.sub_rng(seed, "theme")
    theme_pick = THEME_NAMES[int(th_rng.integers(len(THEME_NAMES)))]  # always drawn: stream is stable
    font_scale = float(th_rng.choice([0.95, 1.0, 1.0, 1.0, 1.05]))
    style_seed = int(th_rng.integers(0, 10_000))
    if theme is None:
        theme = theme_pick
    elif theme not in THEME_NAMES:
        raise ValueError(f"unknown theme {theme!r}")

    dom, cfg = CATALOGUE[domain], tr.density.ranges.get(complexity, CPLX[complexity])
    borderline = (tr.faults.status_margin_abs, tr.faults.status_margin_rel) \
        if tr.faults.status_margin_abs is not None and complexity in tr.density.ranges else None
    mr = dg.sub_rng(seed, "meta")
    pair = dom.pairs[int(mr.integers(len(dom.pairs)))]
    dims = [d for d in dom.entity_dims if d.noun not in pair.exclude_dims]
    perm = mr.permutation(len(dims)).tolist()
    bar_dim, table_dim, bar2_dim = (dims[i] for i in perm[:3])
    series_dim = dom.series_dims[int(mr.integers(len(dom.series_dims)))]
    status_dims = [d for d in dims if d.status_ok]
    status_dim = status_dims[int(mr.integers(len(status_dims)))]
    smetrics = [m for m in dom.status_metrics if pair.a_id not in m.clash]
    smetric = smetrics[int(mr.integers(len(smetrics)))]
    resolution = str(mr.choice(["week", "day", "month"], p=[0.5, 0.3, 0.2]))
    site = dom.sites[int(mr.integers(len(dom.sites)))]
    dash_title = dom.dash_titles[int(mr.integers(len(dom.dash_titles)))]
    extra_pool = [e for e in dom.extra_kpis if e.id not in smetric.clash]
    extra_order = mr.permutation(len(extra_pool)).tolist()
    tab_extra = dom.table_extras[int(mr.integers(len(dom.table_extras)))]
    n_cat, n_series, n_t = _ri(mr, cfg["n_cat"]), _ri(mr, cfg["n_series"]), _ri(mr, cfg["n_t"])
    table_rows_want, n_status_want = _ri(mr, cfg["table_rows"]), _ri(mr, cfg["n_status"])
    ann_templates = (["Total: {v} ", "Period total: {v} "][int(mr.integers(2))],
                     ["Total: {v} ", "Period total: {v} "][int(mr.integers(2))])
    swap_ab = mr.random() < 0.2
    period = dg.make_period(dg.sub_rng(seed, "period"), n_t, resolution)

    # ---- layout --------------------------------------------------------------------------------
    roles = _roles(complexity, dg.sub_rng(seed, "roles"),
                   tr.density.extra_widget_p if complexity in tr.density.ranges else 0.6)
    lr = dg.sub_rng(seed, "layout")
    while True:
        try:
            grid_rows, grid_cols, rects = plan_layout([k for _, k, _ in roles], lr)
            break
        except LayoutError:
            opt = [i for i, r in enumerate(roles) if r[2]]
            if not opt:
                raise
            roles.pop(opt[-1])
    order = sorted(range(len(roles)), key=lambda i: (rects[i][0], rects[i][1]))
    wid = {roles[i][0]: f"w{p + 1}" for p, i in enumerate(order)}
    rect = {roles[i][0]: rects[i] for i in range(len(roles))}
    has = set(wid)

    # ---- titles --------------------------------------------------------------------------------
    used: set[str] = set()
    title: dict[str, str] = {}

    tr_ = dg.sub_rng(seed, "titles")

    def set_title(role: str, *cands: str) -> None:
        first = int(tr_.integers(len(cands)))  # random preferred wording, others are fallbacks
        title[role] = _fit([cands[first]] + [c for i, c in enumerate(cands) if i != first], used)
        used.add(title[role])

    a_s, b_s = pair.a_short, pair.b_short

    def axis_label(short: str, unit: str) -> str:
        return short if unit.lower().rstrip("s") in short.lower() else f"{short} ({unit})"

    extras = [extra_pool[i] for i in extra_order]
    extra_of = {r: extras[k] for k, r in enumerate(r for r in ("kpi_x", "kpi_y") if r in has)}
    set_title("kpi_a", pair.a_name)
    if "kpi_b" in has:
        set_title("kpi_b", pair.b_name)
    for r, ex in extra_of.items():
        set_title(r, ex.name)
    set_title("bar_a", f"{a_s} by {bar_dim.noun}", f"{a_s} per {bar_dim.noun}",
              f"{a_s} split by {bar_dim.noun}")
    if "bar_b" in has:
        B = b_s.capitalize()
        set_title("bar_b", f"{B} by {bar2_dim.noun}", f"{B} per {bar2_dim.noun}",
                  f"{B} split by {bar2_dim.noun}")
    N = table_dim.noun.capitalize()
    set_title("table", f"{a_s} and {b_s} by {table_dim.noun}", f"{N} summary", f"{N} breakdown",
              f"{a_s} and {b_s} per {table_dim.noun}")
    if "line" in has:
        B = b_s.capitalize()
        set_title("line", f"{period['adj']} {b_s} by {series_dim.noun}",
                  f"{B} trend by {series_dim.noun}", f"{B} over time by {series_dim.noun}")
    if "status" in has:
        N, M = status_dim.noun.capitalize(), smetric.name
        set_title("status", f"{N} {M} status", f"{N} {M} alerts", f"{N} {M} monitor")

    # ---- data + widgets ------------------------------------------------------------------------
    n_rows = min(table_rows_want, table_body_cap(grid_rows, rect["table"][2]))
    kinds = ["A", "B", "R", "X"][: {1: 2, 2: 3, 3: 4}[complexity]]
    if swap_ab:
        kinds[0], kinds[1] = "B", "A"
    table, ta, tb, ca, cb = _build_table(
        dg.sub_rng(seed, "table"), wid["table"], title["table"], rect["table"], pair, table_dim, n_rows,
        kinds, tab_extra, n_series * n_t)
    unit_a, unit_b = pair.a_unit, pair.b_unit
    widgets: dict[str, Any] = {"table": table}
    widgets["bar_a"] = _build_bar(
        dg.sub_rng(seed, "bar_a"), wid["bar_a"], title["bar_a"], rect["bar_a"], bar_dim, n_cat, ta,
        axis_label(a_s, unit_a), unit_a, pair.a_id)
    if "bar_b" in has:
        widgets["bar_b"] = _build_bar(
            dg.sub_rng(seed, "bar_b"), wid["bar_b"], title["bar_b"], rect["bar_b"], bar2_dim, n_cat, tb,
            axis_label(b_s.capitalize(), unit_b), unit_b, pair.b_id)
    if "line" in has:
        widgets["line"] = _build_line(
            dg.sub_rng(seed, "line"), wid["line"], title["line"], rect["line"], series_dim, n_series,
            period["x_labels"], tb, axis_label(b_s.capitalize(), unit_b), unit_b, pair.b_id,
            period_hint=4.0 if resolution != "day" else 7.0)
    if "status" in has:
        n_items = min(n_status_want, status_item_cap(grid_rows, rect["status"][2]))
        widgets["status"] = _build_status(
            dg.sub_rng(seed, "status"), wid["status"], title["status"], rect["status"], status_dim,
            max(3, n_items), smetric, borderline)

    kr = dg.sub_rng(seed, "kpi")
    metrics = [Metric(id=pair.a_id, name=pair.a_name, unit=unit_a, value=float(ta)),
               Metric(id=pair.b_id, name=pair.b_name, unit=unit_b, value=float(tb))]
    widgets["kpi_a"] = _kpi(wid["kpi_a"], title["kpi_a"], rect["kpi_a"], pair.a_id, ta, unit_a,
                            "Period total", 0, _delta(kr, period["unit_word"]))
    if "kpi_b" in has:
        widgets["kpi_b"] = _kpi(wid["kpi_b"], title["kpi_b"], rect["kpi_b"], pair.b_id, tb, unit_b,
                                "Period total", 0, _delta(kr, period["unit_word"]))
    for r, ex in extra_of.items():
        v = round(float(kr.uniform(ex.lo, ex.hi)), ex.dec)
        metrics.append(Metric(id=ex.id, name=ex.name, unit=ex.unit, value=float(v)))
        widgets[r] = _kpi(wid[r], title[r], rect[r], ex.id, v, ex.unit, ex.caption, ex.dec,
                          _delta(kr, period["unit_word"]))

    ordered = sorted(widgets.values(), key=lambda w: (w.grid.row, w.grid.col))
    spec = DashboardSpec(
        spec_id=f"d{seed}", seed=seed, domain=domain, title=dash_title,
        subtitle=f"{site} | {period['period_text']} | {period['updated']}",
        theme=Theme(name=theme, font_scale=font_scale, style_seed=style_seed),
        grid_rows=grid_rows, grid_cols=grid_cols, metrics=metrics, widgets=ordered)

    # ---- redundancy groups (text written through the shared apply_rep helper) ------------------
    gr = dg.sub_rng(seed, "groups")
    group_defs = [(pair.a_id, ta, "kpi_a", ca, "bar_a", unit_a, ann_templates[0])]
    if "kpi_b" in has and "line" in has:
        group_defs.append((pair.b_id, tb, "kpi_b", cb, "line", unit_b, ann_templates[1]))
    for metric_id, value, kpi_role, col, chart_role, unit, tmpl in group_defs:
        reps = [
            Representation(widget_id=wid[kpi_role], slot="kpi.value", value=float(value), text_template="{v}"),
            Representation(widget_id=wid["table"], slot=f"table.cell:{n_rows}:{col}", value=float(value),
                           text_template="{v}"),
            Representation(widget_id=wid[chart_role], slot="chart.annotation", value=float(value),
                           text_template=f"{tmpl}{unit}"),
        ]
        reps = [reps[i] for i in gr.permutation(3).tolist()]
        for rep in reps:
            apply_rep(spec, rep, value)
        spec.redundancy_groups.append(RedundancyGroup(metric_id=metric_id, reps=reps))

    # ---- content_also_in -----------------------------------------------------------------------
    shown: dict[str, list[str]] = {}
    for w in spec.widgets:
        ids = {w.metric_id} if hasattr(w, "metric_id") and w.metric_id else set()
        ids |= set(w.ext.get("metric_ids", []))
        for m in ids:
            shown.setdefault(m, []).append(w.id)
    for w in spec.widgets:
        if w.kind in ("bar", "line", "table"):
            ids = ({w.metric_id} if getattr(w, "metric_id", None) else set()) | set(w.ext.get("metric_ids", []))
            other = {o for m in ids for o in shown.get(m, []) if o != w.id}
            w.ext["content_also_in"] = sorted(other, key=lambda s: int(s[1:]))
    return spec


def restyle(spec: DashboardSpec, theme: str, font_scale: float | None = None,
            style_seed: int | None = None, new_spec_id: str | None = None) -> DashboardSpec:
    """Irrelevant-change twin: deep copy where ONLY ``theme`` differs (content/layout/order untouched)."""
    if theme not in THEME_NAMES:
        raise ValueError(f"unknown theme {theme!r}")
    out = spec.model_copy(deep=True)
    if style_seed is None:
        style_seed = (spec.theme.style_seed * 31 + zlib.crc32(theme.encode())) % 10_000
    out.theme = Theme(name=theme, font_scale=spec.theme.font_scale if font_scale is None else font_scale,
                      style_seed=int(style_seed))
    out.spec_id = new_spec_id or f"{spec.spec_id}-{theme}"
    return out
