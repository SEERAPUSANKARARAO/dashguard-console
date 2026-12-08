"""Clean-spec invariants (see docs/ARCHITECTURE.md, ``dashguard.scenario``).

``check_clean_invariants`` returns human-readable violation strings (``[]`` when consistent). It reads
only the spec (plus the optional scenario ``ext`` hints ``total_metric``, ``col_agg``, ``col_decimals``,
``decimals`` when present) and never raises on malformed input.
"""
from __future__ import annotations

import math
import re

from dashguard.models import (
    DOMAINS, THEME_NAMES, BarChart, DashboardSpec, KpiCard, LineChart, StatusPanel, TableWidget,
    derive_state, fmt_number, rep_text,
)

TITLE_MAX = 36
LEGEND_COLOR_KEYS = {"s1", "s2", "s3", "s4"}
_SLOT_TABLE = re.compile(r"^table\.cell:(\d+):(\d+)$")


def _finite(*xs: float) -> bool:
    return all(isinstance(x, (int, float)) and math.isfinite(x) for x in xs)


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _parse_number(text: str) -> tuple[float, int] | None:
    """Parse a printed number like '1,250' or '3.4' -> (value, decimals)."""
    t = text.replace(",", "").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return v, (len(t.split(".")[1]) if "." in t else 0)


def _axis_problems(tag: str, y_min: float, y_max: float, ticks: list[float], vmax: float,
                   vmin: float) -> list[str]:
    out = []
    if not _finite(y_min, y_max, *ticks):
        return [f"{tag}: non-finite axis values"]
    if y_max < vmax - 1e-9:
        out.append(f"{tag}: y_max {y_max} below the largest drawn value {vmax}")
    if vmin < y_min - 1e-9:
        out.append(f"{tag}: drawn value {vmin} below y_min {y_min}")
    if y_max <= y_min:
        out.append(f"{tag}: y_max {y_max} must exceed y_min {y_min}")
    if len(ticks) < 3:
        out.append(f"{tag}: needs at least 3 y_ticks, has {len(ticks)}")
    if any(b <= a for a, b in zip(ticks, ticks[1:])):
        out.append(f"{tag}: y_ticks must be strictly increasing")
    if ticks and (ticks[0] < y_min - 1e-9 or ticks[-1] > y_max + 1e-9):
        out.append(f"{tag}: y_ticks outside [y_min, y_max]")
    return out


def _check_bar(w: BarChart, spec: DashboardSpec, tag: str, out: list[str]) -> None:
    n = len(w.categories)
    if n < 2:
        out.append(f"{tag}: bar chart needs at least 2 categories")
    if not (len(w.drawn_values) == n == len(w.printed_labels)):
        out.append(f"{tag}: len(categories)={n}, len(drawn_values)={len(w.drawn_values)}, "
                   f"len(printed_labels)={len(w.printed_labels)} differ")
        return
    if len(set(w.categories)) != n:
        out.append(f"{tag}: duplicate category names")
    if not _finite(*w.drawn_values) or any(v < 0 for v in w.drawn_values):
        out.append(f"{tag}: drawn values must be finite and >= 0")
        return
    if w.label_decimals < 0:
        out.append(f"{tag}: negative label_decimals")
        return
    for c, v, lab in zip(w.categories, w.drawn_values, w.printed_labels):
        if abs(v - round(v, w.label_decimals)) > 1e-9:
            out.append(f"{tag}: drawn value {v} of '{c}' is not representable with "
                       f"{w.label_decimals} decimals")
        if w.show_value_labels and lab != fmt_number(v, w.label_decimals):
            out.append(f"{tag}: printed label '{lab}' of '{c}' != '{fmt_number(v, w.label_decimals)}'")
    out += _axis_problems(tag, 0.0, w.y_max, w.y_ticks, max(w.drawn_values, default=0.0),
                          min(w.drawn_values, default=0.0))
    _check_total(w, w.drawn_values, spec, tag, out)


def _check_total(w, values: list[float], spec: DashboardSpec, tag: str, out: list[str]) -> None:
    """If the chart declares ``ext['total_metric']`` the drawn values must sum to that metric."""
    mid = w.ext.get("total_metric")
    if not mid:
        return
    try:
        metric = spec.metric(mid)
    except KeyError:
        out.append(f"{tag}: ext.total_metric '{mid}' is not in spec.metrics")
        return
    total = sum(values)
    if not _close(total, metric.value, 1e-9):
        out.append(f"{tag}: drawn values sum to {total:g} but metric '{mid}' is {metric.value:g}")


def _check_line(w: LineChart, spec: DashboardSpec, tag: str, out: list[str]) -> None:
    if len(w.series) < 2:
        out.append(f"{tag}: line chart needs at least 2 series, has {len(w.series)}")
    if len(set(w.x_labels)) != len(w.x_labels) or len(w.x_labels) < 3:
        out.append(f"{tag}: x_labels must be unique and at least 3")
    names = [s.name for s in w.series]
    keys = [s.color_key for s in w.series]
    if len(set(names)) != len(names):
        out.append(f"{tag}: duplicate series names")
    if len(set(keys)) != len(keys) or not set(keys) <= LEGEND_COLOR_KEYS:
        out.append(f"{tag}: series color_keys must be distinct slots in s1..s4, got {keys}")
    for s in w.series:
        if len(s.drawn_values) != len(w.x_labels):
            out.append(f"{tag}: series '{s.name}' has {len(s.drawn_values)} values for "
                       f"{len(w.x_labels)} x labels")
    if sorted((e.name, e.color_key) for e in w.legend) != sorted(zip(names, keys)) \
            or len(w.legend) != len(w.series):
        out.append(f"{tag}: legend {[(e.name, e.color_key) for e in w.legend]} != series "
                   f"{list(zip(names, keys))}")
    if not w.end_labels:
        out.append(f"{tag}: end_labels must be True for line charts")
    vals = [v for s in w.series for v in s.drawn_values]
    if not _finite(*vals):
        out.append(f"{tag}: non-finite series values")
        return
    out += _axis_problems(tag, w.y_min, w.y_max, w.y_ticks, max(vals, default=0.0), min(vals, default=0.0))
    _check_total(w, vals, spec, tag, out)


def _check_table(w: TableWidget, tag: str, out: list[str]) -> None:
    nr, nc = len(w.row_labels), len(w.columns)
    if nr < 2 or nc < 1:
        out.append(f"{tag}: table needs rows and columns")
        return
    if not (len(w.cells) == nr == len(w.cell_values)):
        out.append(f"{tag}: cells/cell_values/row_labels row counts differ")
        return
    if any(len(r) != nc for r in w.cells) or any(len(r) != nc for r in w.cell_values):
        out.append(f"{tag}: ragged cells/cell_values (expected {nc} columns)")
        return
    if len(set(w.row_labels)) != nr or len(set(w.columns)) != nc:
        out.append(f"{tag}: duplicate row labels or column headers")
    for r in range(nr):
        for c in range(nc):
            v, text = w.cell_values[r][c], w.cells[r][c]
            if v is None:
                continue
            parsed = _parse_number(text)
            if parsed is None or not _finite(v):
                out.append(f"{tag}: cell ({r},{c}) text '{text}' is not a number but has value {v}")
            elif text != fmt_number(v, parsed[1]):
                out.append(f"{tag}: cell ({r},{c}) text '{text}' != formatted value {fmt_number(v, parsed[1])}")
    agg = w.ext.get("col_agg")
    if agg and w.total_row and len(agg) == nc:
        body = list(range(nr - 1))
        for c, kind in enumerate(agg):
            dec = (w.ext.get("col_decimals") or [None] * nc)[c]
            if kind == "sum":
                s = sum(w.cell_values[r][c] or 0.0 for r in body)
                if not _close(s, w.cell_values[-1][c] or 0.0, 1e-9):
                    out.append(f"{tag}: total of column '{w.columns[c]}' is {w.cell_values[-1][c]} "
                               f"but rows sum to {s:g}")
            elif kind.startswith("ratio:"):
                try:
                    _, num, den, scale = kind.split(":")
                    num, den, scale = int(num), int(den), float(scale)
                    d = 1 if dec is None else dec
                    for r in range(nr):
                        if r == nr - 1:
                            n_ = sum(w.cell_values[x][num] for x in body)
                            d_ = sum(w.cell_values[x][den] for x in body)
                        else:
                            n_, d_ = w.cell_values[r][num], w.cell_values[r][den]
                        exp = round(scale * n_ / d_, d)
                        if not _close(exp, w.cell_values[r][c], 1e-9):
                            out.append(f"{tag}: ratio column '{w.columns[c]}' row '{w.row_labels[r]}' is "
                                       f"{w.cell_values[r][c]} but derives to {exp}")
                except (ValueError, IndexError, TypeError, ZeroDivisionError):
                    out.append(f"{tag}: malformed ratio spec '{kind}'")


def _check_status(w: StatusPanel, tag: str, out: list[str]) -> None:
    n = len(w.items)
    if not 3 <= n <= 6:
        out.append(f"{tag}: status panel needs 3..6 items, has {n}")
    names = [i.name for i in w.items]
    if len(set(names)) != n:
        out.append(f"{tag}: duplicate status item names")
    low = w.rule_text.lower()
    if not all(word in low for word in ("green", "amber", "red")):
        out.append(f"{tag}: rule_text must name green, amber and red, got '{w.rule_text}'")
    for i in w.items:
        if not _finite(i.value, i.threshold_warn, i.threshold_alert):
            out.append(f"{tag}: item '{i.name}' has non-finite numbers")
            continue
        d = derive_state(i)
        if not (i.true_state == d == i.drawn_state):
            out.append(f"{tag}: item '{i.name}' true_state={i.true_state} derived={d} "
                       f"drawn_state={i.drawn_state}")
        ordered = (i.threshold_warn < i.threshold_alert) if i.higher_is_worse \
            else (i.threshold_warn > i.threshold_alert)
        if not ordered:
            out.append(f"{tag}: item '{i.name}' thresholds not ordered for higher_is_worse={i.higher_is_worse}")
        if i.value in (i.threshold_warn, i.threshold_alert):
            out.append(f"{tag}: item '{i.name}' value sits exactly on a threshold (ambiguous state)")
        for t in (i.threshold_warn, i.threshold_alert):
            if f"{t:g}" not in w.rule_text:
                out.append(f"{tag}: threshold {t:g} of '{i.name}' missing from rule_text '{w.rule_text}'")
    if len({(i.threshold_warn, i.threshold_alert, i.higher_is_worse) for i in w.items}) > 1:
        out.append(f"{tag}: items use different thresholds but the panel prints one rule")
    if n >= 2 and len({i.true_state for i in w.items}) < 2:
        out.append(f"{tag}: all status items share one state (needs a mix)")


def _check_kpi(w: KpiCard, tag: str, out: list[str]) -> None:
    if not w.printed_text.strip():
        out.append(f"{tag}: empty printed_text")
        return
    dec = w.ext.get("decimals")
    if dec is not None and w.printed_text != fmt_number(w.value, dec):
        out.append(f"{tag}: printed_text '{w.printed_text}' != '{fmt_number(w.value, dec)}'")
    parsed = _parse_number(w.printed_text)
    if parsed is None or abs(parsed[0] - w.value) > 0.5 * 10 ** -parsed[1] + 1e-9:
        out.append(f"{tag}: printed_text '{w.printed_text}' does not represent value {w.value}")


def _check_groups(spec: DashboardSpec, out: list[str]) -> None:
    if not spec.redundancy_groups:
        out.append("no redundancy group: every dashboard needs at least one")
    seen_slots: set[tuple[str, str]] = set()
    seen_metrics: set[str] = set()
    for g in spec.redundancy_groups:
        try:
            _check_group(spec, g, seen_slots, seen_metrics, out)
        except (IndexError, KeyError, TypeError, ValueError, AttributeError) as e:  # malformed input
            out.append(f"group '{g.metric_id}': malformed ({type(e).__name__}: {e})")


def _check_group(spec: DashboardSpec, g, seen_slots: set, seen_metrics: set, out: list[str]) -> None:
    tag = f"group '{g.metric_id}'"
    if g.metric_id in seen_metrics:
        out.append(f"{tag}: duplicate group for one metric")
    seen_metrics.add(g.metric_id)
    try:
        metric = spec.metric(g.metric_id)
    except KeyError:
        out.append(f"{tag}: metric is not in spec.metrics")
        return
    if len(g.reps) != 3:
        out.append(f"{tag}: needs exactly 3 reps, has {len(g.reps)}")
    if len({r.widget_id for r in g.reps}) != len(g.reps):
        out.append(f"{tag}: reps must live in different widgets")
    for rep in g.reps:
        rtag = f"{tag} rep {rep.widget_id}/{rep.slot}"
        if (rep.widget_id, rep.slot) in seen_slots:
            out.append(f"{rtag}: slot used twice")
        seen_slots.add((rep.widget_id, rep.slot))
        try:
            w = spec.widget(rep.widget_id)
        except KeyError:
            out.append(f"{rtag}: widget does not exist")
            continue
        if not _close(rep.value, metric.value, 1e-9):
            out.append(f"{rtag}: rep.value {rep.value:g} != metric value {metric.value:g}")
        if rep.decimals < 0 or "{v}" not in rep.text_template:
            out.append(f"{rtag}: bad template/decimals")
            continue
        expected = rep_text(rep)
        if rep.slot == "kpi.value":
            if not isinstance(w, KpiCard):
                out.append(f"{rtag}: kpi.value slot on a {w.kind} widget")
                continue
            if w.printed_text != expected:
                out.append(f"{rtag}: printed_text '{w.printed_text}' != '{expected}'")
            if not _close(w.value, rep.value, 1e-9):
                out.append(f"{rtag}: KPI value {w.value:g} != rep.value {rep.value:g}")
            if w.metric_id != g.metric_id:
                out.append(f"{rtag}: KPI metric_id '{w.metric_id}' != group metric '{g.metric_id}'")
        elif _SLOT_TABLE.match(rep.slot):
            if not isinstance(w, TableWidget):
                out.append(f"{rtag}: table slot on a {w.kind} widget")
                continue
            r, c = (int(x) for x in _SLOT_TABLE.match(rep.slot).groups())
            if r >= len(w.cells) or c >= len(w.columns):
                out.append(f"{rtag}: cell index out of range")
                continue
            if w.cells[r][c] != expected:
                out.append(f"{rtag}: cell text '{w.cells[r][c]}' != '{expected}'")
            if w.cell_values[r][c] is None or not _close(w.cell_values[r][c], rep.value, 1e-9):
                out.append(f"{rtag}: cell value {w.cell_values[r][c]} != rep.value {rep.value:g}")
        elif rep.slot == "chart.annotation":
            if not isinstance(w, (BarChart, LineChart)):
                out.append(f"{rtag}: chart.annotation slot on a {w.kind} widget")
                continue
            if w.annotation_text != expected:
                out.append(f"{rtag}: annotation '{w.annotation_text}' != '{expected}'")
            if not w.ext.get("total_metric"):
                out.append(f"{rtag}: annotated chart must declare ext.total_metric (annotation is a sum)")
        else:
            out.append(f"{rtag}: unknown slot grammar")
        if w.kind in ("bar", "line", "table"):
            others = {r2.widget_id for r2 in g.reps if r2.widget_id != w.id}
            missing = others - set(w.ext.get("content_also_in", []))
            if missing:
                out.append(f"{rtag}: ext.content_also_in lacks {sorted(missing)}")


def check_clean_invariants(spec: DashboardSpec) -> list[str]:
    """Return violations of the clean-spec contract; ``[]`` means the spec is clean and consistent."""
    out: list[str] = []
    if spec.domain not in DOMAINS:
        out.append(f"unknown domain {spec.domain!r}")
    if not spec.title.strip() or not spec.spec_id.strip():
        out.append("empty title or spec_id")
    if spec.theme.name not in THEME_NAMES or not 0.9 <= spec.theme.font_scale <= 1.2:
        out.append(f"bad theme {spec.theme!r}")
    if spec.grid_rows < 1 or spec.grid_cols < 1:
        out.append("grid must be at least 1x1")
    if not 3 <= len(spec.widgets) <= 8:
        out.append(f"expected 3..8 widgets, found {len(spec.widgets)}")
    ids = [w.id for w in spec.widgets]
    if len(set(ids)) != len(ids):
        out.append(f"duplicate widget ids: {sorted({i for i in ids if ids.count(i) > 1})}")
    titles = [w.title for w in spec.widgets]
    for t in sorted({t for t in titles if titles.count(t) > 1}):
        out.append(f"duplicate panel title '{t}'")
    mids = [m.id for m in spec.metrics]
    if len(set(mids)) != len(mids):
        out.append("duplicate metric ids")
    if not all(_finite(m.value) for m in spec.metrics):
        out.append("non-finite metric value")

    taken: dict[tuple[int, int], str] = {}
    for w in spec.widgets:
        tag = f"{w.id} '{w.title}'"
        g = w.grid
        if not w.title.strip() or len(w.title) > TITLE_MAX:
            out.append(f"{tag}: title must be 1..{TITLE_MAX} chars, has {len(w.title)}")
        if w.blank:
            out.append(f"{tag}: widget is blank")
        if g.row_span < 1 or g.col_span < 1 or g.row < 0 or g.col < 0 \
                or g.row + g.row_span > spec.grid_rows or g.col + g.col_span > spec.grid_cols:
            out.append(f"{tag}: grid cell (row={g.row}, col={g.col}, spans={g.row_span}x{g.col_span}) "
                       f"outside the {spec.grid_rows}x{spec.grid_cols} grid")
            continue
        for r in range(g.row, g.row + g.row_span):
            for c in range(g.col, g.col + g.col_span):
                if (r, c) in taken:
                    out.append(f"{tag}: overlaps {taken[(r, c)]} at grid cell ({r},{c})")
                taken[(r, c)] = w.id
        also = w.ext.get("content_also_in")
        if also is not None:
            bad = [x for x in also if x not in ids or x == w.id]
            if bad or not isinstance(also, list):
                out.append(f"{tag}: ext.content_also_in references unknown/own widgets {bad}")
        try:
            if isinstance(w, BarChart):
                _check_bar(w, spec, tag, out)
            elif isinstance(w, LineChart):
                _check_line(w, spec, tag, out)
            elif isinstance(w, TableWidget):
                _check_table(w, tag, out)
            elif isinstance(w, StatusPanel):
                _check_status(w, tag, out)
            elif isinstance(w, KpiCard):
                _check_kpi(w, tag, out)
                if w.metric_id not in mids:
                    out.append(f"{tag}: metric_id '{w.metric_id}' is not in spec.metrics")
                else:
                    m = spec.metric(w.metric_id)
                    if not _close(m.value, w.value, 1e-9):
                        out.append(f"{tag}: KPI value {w.value:g} != metric '{m.id}' value {m.value:g}")
        except (IndexError, KeyError, TypeError, ValueError, AttributeError) as e:  # malformed input
            out.append(f"{tag}: malformed widget ({type(e).__name__}: {e})")
    _check_groups(spec, out)
    return out
