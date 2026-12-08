"""Independent re-audit of a rendered dashboard from render artifacts only.

``audit_artifacts(meta, arr)`` looks at the PNG pixels and the text layer of a dashboard and reports
every content-integrity defect it can *measure*, with no knowledge of the generation spec, the fault
record or the reference answer:

=========================  ==============================================================  ============
defect                     how it is detected                                              evidence
=========================  ==============================================================  ============
value_mismatch             text layer: KPI value vs 'Total' table cell vs chart annotation  text
label_geometry_mismatch    bar label (text) vs bar height measured from pixels             pixels
blank_panel                panel with a title but no content text and no content pixels     text+pixels
status_threshold_mismatch  light colour (pixels) vs printed value + printed rule text       pixels+text
legend_swap                legend swatch colour (pixels) vs end-label ink colour (pixels)  pixels
=========================  ==============================================================  ============

The result is compared with ``Task.answer`` by ``checks``. This module must stay free of imports
from ``dashguard.tasks`` / ``dashguard.faults`` and must not read specs or fault records.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from dashguard.models import RenderMeta

from . import _img
from . import _measure as M
from ._text import (TextLayer, annotation_number, cy, decimals, norm, parse_num, parse_rule, table_view)

# thresholds (documented in README.md)
LABEL_GAP_DETECT_PX = 6.0  # a bar label disagrees with the measured height by more than this many px
VALUE_TOL_REL = 1e-9  # printed numbers are compared exactly (they are integers or fixed decimals)
BLANK_INK_FRAC = 0.002  # panel body counts as empty below this share of non-background pixels
SAME_COLOUR_MAX_DIST = 40.0  # a swatch/ink colour farther than this from every palette colour is unknown


@dataclass
class Finding:
    fault_type: str
    widget_id: str
    widget_title: str
    elements: list[str] = field(default_factory=list)  # acceptable element names (may be several)
    detail: str = ""
    metrics: dict = field(default_factory=dict)

    @property
    def element(self) -> Optional[str]:
        return self.elements[0] if self.elements else None


@dataclass
class AuditResult:
    findings: list[Finding] = field(default_factory=list)
    unverifiable: list[str] = field(default_factory=list)  # things that could not be measured (not defects)
    info: dict = field(default_factory=dict)

    def of(self, fault_type: str) -> list[Finding]:
        return [f for f in self.findings if f.fault_type == fault_type]


def _same(a: float, b: float, dec: int = 0) -> bool:
    return abs(a - b) <= 0.5 * 10.0 ** (-dec) + VALUE_TOL_REL * max(abs(a), abs(b))


# --------------------------------------------------------------------------- value mismatch (text)
def detect_value_mismatch(tl: TextLayer, res: AuditResult) -> None:
    """Three printed copies of one metric: KPI value, table 'Total' cell, chart annotation total.

    Group inference from the text layer alone. A table column is the metric's column when the printed
    body rows sum to the value printed by a KPI or an annotation (the table body is never corrupted,
    so its sum is the consensus total). Then, per candidate column with body sum S:
    * K = KPI values equal to S, A = annotation totals equal to S, T = the printed Total cell;
    * T != S and K, A both equal S  -> the table Total cell is the odd copy;
    * T == S and exactly one of K, A matches S -> the odd copy is the unmatched KPI (caption mentions
      'total') or the unmatched annotation, whichever is missing.
    Columns that match neither K nor A (rates, headcount) are not part of a group and are ignored.
    """
    kpis = [(i, parse_num(i.text)) for i in tl.items if i.role == "kpi_value" and i.widget_id]
    kpis = [(i, v) for i, v in kpis if v is not None]
    annos = [(i, annotation_number(i)) for i in tl.items if i.role == "annotation" and i.widget_id]
    annos = [(i, v) for i, v in annos if v is not None]
    matched_k: set[int] = set()
    matched_a: set[int] = set()
    odd: list[tuple[str, str, str, float, float]] = []  # (kind, widget id, element, shown, consensus)
    partial: list[tuple[str, float, int]] = []  # (missing kind, consensus, decimals)
    for wid in tl.widget_ids():
        tv = table_view(tl, wid)
        if tv is None or tv.total_row is None:
            continue
        for c in range(len(tv.headers)):
            body = tv.column(c)
            if not body or any(v is None for v in body):
                continue
            dec = max(decimals(tv.cells[(r, c)].text) for r in range(len(tv.rows))
                      if r != tv.total_row and (r, c) in tv.cells)
            s = round(float(sum(body)), dec)
            t = tv.value(tv.total_row, c)
            if t is None:
                continue
            ks = [(i, v) for i, v in kpis if _same(v, s, max(dec, decimals(i.text)))]
            as_ = [(i, v) for i, v in annos if _same(v, s, max(dec, decimals(i.text)))]
            n_ext = (len(ks) > 0) + (len(as_) > 0)
            if n_ext == 0:
                continue
            matched_k.update(id(i) for i, _ in ks)
            matched_a.update(id(i) for i, _ in as_)
            if not _same(t, s, dec):
                if n_ext == 2:
                    odd.append(("table", wid, " ".join(tv.rows[tv.total_row].text.split()), t, s))
                else:
                    res.unverifiable.append(f"table column {c} of {tl.title(wid)!r}: Total {t:g} != rows {s:g} "
                                            "and only one other copy agrees")
            else:
                if len(ks) == 0:
                    partial.append(("kpi", s, dec))
                elif len(as_) == 0:
                    partial.append(("annotation", s, dec))
    for kind, s, dec in partial:
        if kind == "kpi":
            cands = []
            for i, v in kpis:
                if id(i) in matched_k:
                    continue
                caps = " ".join(x.text for x in tl.of(i.widget_id, "kpi_caption")).casefold()
                if "total" in caps:
                    cands.append((i, v))
            pool = cands
        else:
            pool = [(i, v) for i, v in annos if id(i) not in matched_a]
        if len(pool) == 1:
            i, v = pool[0]
            odd.append((kind, i.widget_id, "", v, s))
        elif len(pool) > 1:
            # several unmatched candidates: keep the one whose number has the same magnitude as the consensus
            near = [p for p in pool if 0.2 <= (abs(p[1]) / abs(s) if s else 9) <= 5.0]
            if len(near) == 1:
                odd.append((kind, near[0][0].widget_id, "", near[0][1], s))
            else:
                res.unverifiable.append(f"{len(pool)} unmatched {kind} candidates for consensus {s:g}")
        elif not any(not [i for i in tl.of(w) if i.role != "title"] for w in tl.widget_ids()):
            # (a missing copy is expected when a panel is blank; the blank-panel detector reports that)
            res.unverifiable.append(f"no {kind} candidate found for consensus total {s:g}")
    for kind, wid, element, shown, s in odd:
        rel = abs(shown - s) / abs(s) if s else float("inf")
        res.findings.append(Finding(
            "value_mismatch", wid, tl.title(wid), [element] if element else [],
            f"{kind} shows {shown:g} but the other copies / table rows give {s:g} (relative difference {rel:.1%})",
            {"kind": kind, "shown": shown, "consensus": s, "rel_diff": rel}))


# --------------------------------------------------------------------------- blank panels
def detect_blank_panels(tl: TextLayer, arr: np.ndarray, res: AuditResult) -> None:
    """A panel is blank if its text layer holds the title only AND its body is a single colour."""
    for wid in tl.widget_ids():
        if tl.title_item(wid) is None:
            continue
        content = [i for i in tl.of(wid) if i.role != "title"]
        ink = M.panel_is_empty(arr, tl, wid)
        if ink is None:
            continue
        if not content and ink <= BLANK_INK_FRAC:
            res.findings.append(Finding("blank_panel", wid, tl.title(wid), [], "title only; body pixels empty",
                                        {"ink_frac": ink}))
        elif not content or ink <= BLANK_INK_FRAC:
            res.unverifiable.append(f"{tl.title(wid)!r}: text layer ({len(content)} items) and pixels "
                                    f"(ink {ink:.3f}) disagree about emptiness")


# --------------------------------------------------------------------------- label vs geometry
def bar_label_pairs(tl: TextLayer, arr: np.ndarray, wid: str):
    """[(label item, printed value, BarMeas)] for a bar chart, pairing by horizontal position."""
    bm = M.measure_bar_chart(arr, tl, wid)
    if bm is None or not bm.bars:
        return bm, []
    out = []
    for it in tl.of(wid, "bar_label"):
        v = parse_num(it.text)
        if v is None:
            continue
        cx_ = (it.bbox[0] + it.bbox[2]) / 2.0
        bar = min(bm.bars, key=lambda b: abs(b.cx - cx_))
        if abs(bar.cx - cx_) > (bar.x1 - bar.x0):
            continue
        out.append((it, v, bar))
    return bm, out


def detect_label_geometry(tl: TextLayer, arr: np.ndarray, res: AuditResult) -> None:
    for wid in tl.widget_ids():
        if not tl.of(wid, "bar_label"):
            continue
        bm, pairs = bar_label_pairs(tl, arr, wid)
        if bm is None:
            res.unverifiable.append(f"{tl.title(wid)!r}: bar chart axis could not be calibrated")
            continue
        if bm.problems or not bm.baseline_drawn:
            res.unverifiable.append(f"{tl.title(wid)!r}: {bm.problems or 'baseline row not drawn'}")
            continue
        span_px = (bm.axis.ticks[-1][0] - bm.axis.ticks[0][0]) * bm.axis.px_per_unit
        for it, printed, bar in pairs:
            gap = abs(printed - bar.value)
            gap_px = gap * bm.axis.px_per_unit
            if gap_px > LABEL_GAP_DETECT_PX:
                res.findings.append(Finding(
                    "label_geometry_mismatch", wid, tl.title(wid), [bar.category],
                    f"bar {bar.category!r}: printed {printed:g} but drawn height reads {bar.value:.0f} "
                    f"({gap_px:.0f} px, {gap_px / span_px:.0%} of the labelled axis)",
                    {"printed": printed, "measured": bar.value, "gap_px": gap_px, "gap_frac": gap_px / span_px,
                     "axis_span_px": span_px}))


# --------------------------------------------------------------------------- status lights
def status_rows(tl: TextLayer, arr: np.ndarray, meta: RenderMeta, wid: str):
    """[(name, printed value or None, pixel state, colour distance, light colour)] of a status panel."""
    names = sorted(tl.of(wid, "status_name"), key=lambda i: cy(i.bbox))
    vals = tl.of(wid, "status_value")
    lights = [lb for lb in meta.lights if lb.widget_id == wid]
    out = []
    for n in names:
        yv = cy(n.bbox)
        v = min(vals, key=lambda i: abs(cy(i.bbox) - yv), default=None)
        value = parse_num(v.text) if v is not None and abs(cy(v.bbox) - yv) < 6 else None
        lb = min(lights, key=lambda b: abs((b.bbox[1] + b.bbox[3]) / 2 - yv), default=None)
        if lb is None or abs((lb.bbox[1] + lb.bbox[3]) / 2 - yv) > 10:
            out.append((" ".join(n.text.split()), value, None, None, None))
            continue
        rgb = M.light_colour(arr, lb.bbox)
        st, d = M.status_state(rgb)
        out.append((" ".join(n.text.split()), value, st, d, rgb))
    return out


def detect_status(tl: TextLayer, arr: np.ndarray, meta: RenderMeta, res: AuditResult) -> None:
    for wid in tl.widget_ids():
        if not tl.of(wid, "status_name"):
            continue
        rule_item = (tl.of(wid, "rule") or [None])[0]
        rule = parse_rule(rule_item.text) if rule_item is not None else None
        if rule is None:
            res.unverifiable.append(f"{tl.title(wid)!r}: threshold rule text could not be parsed")
            continue
        for name, value, pix, d, rgb in status_rows(tl, arr, meta, wid):
            if pix is None or value is None:
                res.unverifiable.append(f"{tl.title(wid)!r}/{name!r}: light or printed value not found")
                continue
            if d > SAME_COLOUR_MAX_DIST:
                res.unverifiable.append(f"{tl.title(wid)!r}/{name!r}: light colour {rgb} matches no palette status colour")
                continue
            txt = rule.state(value)
            if txt is None:
                res.unverifiable.append(f"{tl.title(wid)!r}/{name!r}: value {value:g} sits on a threshold")
                res.info.setdefault("status_margins", []).append((tl.title(wid), name, 0.0))
                continue
            # distance of the printed value to the nearest printed threshold (reported; tier-dependent minimum)
            res.info.setdefault("status_margins", []).append(
                (tl.title(wid), name, min(abs(value - rule.warn), abs(value - rule.alert))))
            if txt != pix:
                res.findings.append(Finding(
                    "status_threshold_mismatch", wid, tl.title(wid), [name],
                    f"{name!r}: value {value:g} and rule '{rule_item.text}' give {M.STATE_WORD[txt]}, "
                    f"the light is {M.STATE_WORD[pix]}",
                    {"value": value, "rule_state": txt, "pixel_state": pix, "colour": rgb,
                     "steps": abs(["ok", "warn", "alert"].index(txt) - ["ok", "warn", "alert"].index(pix))}))


# --------------------------------------------------------------------------- legend vs end labels
def legend_rows(tl: TextLayer, arr: np.ndarray, meta: RenderMeta, wid: str):
    """[(series name, legend colour word, end-label colour word, legend rgb, end rgb, distance between them)]."""
    ends = M.end_label_colours(arr, tl, wid)
    swatches = [s for s in meta.swatches if s.widget_id == wid]
    legend_items = tl.of(wid, "legend")
    rows = []
    for it in legend_items:
        name = " ".join(it.text.split())
        if not swatches:
            continue
        sw = min(swatches, key=lambda s: abs((s.bbox[3] + s.bbox[1]) / 2 - cy(it.bbox)) + abs(it.bbox[0] - s.bbox[2]))
        lrgb = M.swatch_colour(arr, sw.bbox)
        lword, ld = M.series_colour_name(lrgb)
        ergb = ends.get(name)
        if ergb is None:
            rows.append((name, lword, None, lrgb, None, None))
            continue
        eword, ed = M.series_colour_name(ergb)
        rows.append((name, lword, eword, lrgb, ergb, _img.dist(lrgb, ergb)))
    return rows


def detect_legend_swap(tl: TextLayer, arr: np.ndarray, meta: RenderMeta, res: AuditResult) -> None:
    for wid in tl.widget_ids():
        if not tl.of(wid, "legend"):
            continue
        rows = legend_rows(tl, arr, meta, wid)
        if not rows:
            res.unverifiable.append(f"{tl.title(wid)!r}: legend swatches not found")
            continue
        bad = [r for r in rows if r[2] is not None and r[1] != r[2]]
        missing = [r[0] for r in rows if r[2] is None]
        if missing:
            res.unverifiable.append(f"{tl.title(wid)!r}: no end label for legend entries {missing}")
        if bad:
            res.findings.append(Finding(
                "legend_swap", wid, tl.title(wid), [r[0] for r in bad],
                "legend swatch colour != end-label colour for " + ", ".join(
                    f"{r[0]!r} (legend {r[1]}, line {r[2]})" for r in bad),
                {"mismatched": {r[0]: (r[1], r[2]) for r in bad}, "swatch_dist": min(r[5] for r in bad)}))


# --------------------------------------------------------------------------- entry point
def audit_artifacts(meta: RenderMeta, arr: np.ndarray, tl: Optional[TextLayer] = None) -> AuditResult:
    """Run every detector. Never raises for a detector failure: it is recorded as ``unverifiable``."""
    tl = tl or TextLayer(meta)
    res = AuditResult()
    for name, fn in (("value_mismatch", lambda: detect_value_mismatch(tl, res)),
                     ("blank_panel", lambda: detect_blank_panels(tl, arr, res)),
                     ("label_geometry", lambda: detect_label_geometry(tl, arr, res)),
                     ("status", lambda: detect_status(tl, arr, meta, res)),
                     ("legend", lambda: detect_legend_swap(tl, arr, meta, res))):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - a detector crash must not hide the others
            res.unverifiable.append(f"detector {name} crashed: {type(e).__name__}: {e}")
    return res
