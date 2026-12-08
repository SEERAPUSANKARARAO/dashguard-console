"""Pixel measurements of chart geometry and colours.

Inputs are the decoded PNG and the text layer. ``RenderMeta`` geometry (panel boxes, light and
swatch boxes) is used only as a *search region*; every value reported here is measured from pixels:

* the value axis is re-derived from the tick label strings and positions (``calibrate_axis``) and
  checked against the pixels (the baseline row must be drawn);
* bars are found as runs of one solid colour just above the baseline and their top edge is scanned;
* line markers are found as 5x5-erosion blobs of the series colour (lines are 2.8 px wide, discs are
  7.6 px) and their centroid gives the point;
* colours (lights, swatches, end labels) are classified to the nearest palette colour word.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from dashguard.models import RenderMeta, TextItem
from dashguard.render.palette import COLOR_NAMES, STATUS_COLOR_NAMES, THEMES, hex_to_rgb

from . import _img
from ._text import TextLayer, cx, cy, norm, parse_pure

# palette reference colours: every (theme, slot) series colour with its colour word, every status colour
SERIES_REF: list[tuple[str, tuple[int, int, int]]] = [
    (COLOR_NAMES[t][s], hex_to_rgb(THEMES[t]["series"][s])) for t in THEMES for s in ("s1", "s2", "s3", "s4")
]
STATUS_REF: list[tuple[str, tuple[int, int, int]]] = [
    (st, hex_to_rgb(THEMES[t]["status"][st])) for t in THEMES for st in ("ok", "warn", "alert")
]
STATE_WORD = dict(STATUS_COLOR_NAMES)  # ok -> green ...


def nearest(rgb, refs) -> tuple[str, float]:
    best = min(refs, key=lambda r: _img.dist(rgb, r[1]))
    return best[0], _img.dist(rgb, best[1])


def series_colour_name(rgb) -> tuple[str, float]:
    """Colour word (blue/orange/pink/cyan) and distance of the nearest palette series colour."""
    return nearest(rgb, SERIES_REF)


def status_state(rgb) -> tuple[str, float]:
    """Status state (ok/warn/alert) and distance of the nearest palette status colour."""
    return nearest(rgb, STATUS_REF)


# --------------------------------------------------------------------------- axis calibration
@dataclass
class VAxis:
    """Linear map between pixel row and value for a vertical value axis, from tick labels."""

    wid: str
    ticks: list[tuple[float, float]]  # (value, row coordinate)
    a: float  # value = a * row + b
    b: float
    resid: float  # max |fit residual| in px
    label_ids: frozenset = frozenset()  # id() of the tick label items that were used

    def value_at(self, row: float) -> float:
        return self.a * row + self.b

    def row_of(self, value: float) -> float:
        return (value - self.b) / self.a

    @property
    def px_per_unit(self) -> float:
        return abs(1.0 / self.a)


def calibrate_axis(tl: TextLayer, wid: str) -> Optional[VAxis]:
    """Fit value <-> pixel row from the numeric tick labels of a chart (labels share a right edge).

    A tick label is vertically centred on its gridline (centre = gridline row + 0.5), so the
    gridline row of tick ``t`` is ``centre_y - 0.5``.
    """
    cands = [i for i in tl.of(wid, "tick") if parse_pure(i.text) is not None]
    if len(cands) < 3:
        return None
    # y tick labels are right-aligned: cluster by right edge, keep the biggest cluster
    cands.sort(key=lambda i: i.bbox[2])
    best: list[TextItem] = []
    for k in range(len(cands)):
        grp = [i for i in cands if abs(i.bbox[2] - cands[k].bbox[2]) <= 1.5]
        if len(grp) > len(best):
            best = grp
    if len(best) < 3:
        return None
    pts = sorted((parse_pure(i.text), cy(i.bbox) - 0.5) for i in best)
    vals = np.array([p[0] for p in pts], dtype=float)
    rows = np.array([p[1] for p in pts], dtype=float)
    if len(set(vals.tolist())) < 3 or np.ptp(rows) < 20:
        return None
    a, b = np.polyfit(rows, vals, 1)
    if a >= 0:  # value must fall with the row index (row 0 is the top)
        return None
    resid = float(np.abs(a * rows + b - vals).max() / abs(a))
    return VAxis(wid=wid, ticks=[(float(v), float(r)) for v, r in zip(vals, rows)], a=float(a), b=float(b),
                 resid=resid, label_ids=frozenset(id(i) for i in best))


def plot_span(tl: TextLayer, wid: str, axis: VAxis, panel: tuple) -> tuple[int, int]:
    """Horizontal search range [x0, x1) of the plot area: right of the tick labels, inside the panel."""
    ticks = [i for i in tl.of(wid, "tick") if id(i) in axis.label_ids]
    x0 = int(max(i.bbox[2] for i in ticks)) + 4 if ticks else int(panel[0]) + 10
    x1 = int(panel[2]) - 8
    ends = tl.of(wid, "end_label")
    if ends:
        x1 = int(min(i.bbox[0] for i in ends)) - 8
    return x0, max(x0 + 10, x1)


def panel_background(arr: np.ndarray, panel: tuple) -> tuple[int, int, int]:
    x0, y0, x1, y1 = panel
    return _img.mode_colour(_img.crop(arr, (x0 + 6, y0 + 6, x1 - 6, y1 - 6)))


# --------------------------------------------------------------------------- bars
@dataclass
class BarMeas:
    x0: int
    x1: int
    cx: float
    top: int  # first row of the bar colour
    height_px: int
    value: float
    colour: tuple[int, int, int]
    category: str = ""


@dataclass
class BarChartMeas:
    wid: str
    axis: VAxis
    baseline: int
    bars: list[BarMeas]
    baseline_drawn: bool
    problems: list[str] = field(default_factory=list)


def measure_bar_chart(arr: np.ndarray, tl: TextLayer, wid: str) -> Optional[BarChartMeas]:
    """Measure every bar of a vertical bar chart from pixels. None if the panel has no value axis."""
    panel = tl.panel.get(wid)
    axis = calibrate_axis(tl, wid) if panel else None
    if axis is None:
        return None
    bg = panel_background(arr, panel)
    x0, x1 = plot_span(tl, wid, axis, panel)
    zero_row = axis.row_of(0.0)
    base = int(round(zero_row))
    h, w = arr.shape[:2]
    problems: list[str] = []
    seg = arr[base, x0:x1]
    drawn = float((_img.l1(seg, bg) > 30).mean()) if seg.size else 0.0
    baseline_drawn = drawn >= 0.85
    scan_row = base - 2
    if scan_row < 0 or scan_row >= h:
        return BarChartMeas(wid, axis, base, [], baseline_drawn, ["baseline outside the image"])
    row = arr[scan_row, x0:x1]
    mask = _img.l1(row, bg) > 30
    bars: list[BarMeas] = []
    for a, b in _img.runs(mask):
        if b - a < 4:
            continue
        mid = (a + b) // 2
        colour = tuple(int(c) for c in row[mid])
        same = _img.l1(row[a:b], colour) <= 8
        if not same.all():  # a run that is not one solid colour is not a bar (text, gridline crossing)
            continue
        col = arr[:, x0 + mid]
        top = scan_row
        while top - 1 >= 0 and int(_img.l1(col[top - 1], colour)) <= 12:
            top -= 1
        height_px = base - top
        bars.append(BarMeas(x0 + a, x0 + b, x0 + (a + b) / 2.0, top, height_px,
                            axis.value_at(float(top)), colour))
    cats = sorted((i for i in tl.of(wid, "tick") if id(i) not in axis.label_ids and cy(i.bbox) > base),
                  key=lambda i: cx(i.bbox))
    if len(cats) != len(bars):
        problems.append(f"{len(bars)} bars found but {len(cats)} category labels")
    else:
        for bar, c in zip(bars, cats):
            bar.category = " ".join(c.text.split())
    return BarChartMeas(wid, axis, base, bars, baseline_drawn, problems)


# --------------------------------------------------------------------------- lines
@dataclass
class PointMeas:
    x: float
    y: float  # row coordinate of the marker centre
    value: float
    area: int  # marker pixels found (a hidden / overlapped marker has a small area)
    estimated: bool = False  # marker hidden behind another series: position extrapolated from the line segments


@dataclass
class LineChartMeas:
    wid: str
    axis: VAxis
    x_labels: list[str]
    x_centres: list[float]
    series_colour: dict[str, tuple[int, int, int]]  # series name -> pixel colour of its end label
    series_word: dict[str, str]
    points: dict[str, list[Optional[PointMeas]]]  # series -> point per x label
    problems: list[str] = field(default_factory=list)


def end_label_colours(arr: np.ndarray, tl: TextLayer, wid: str) -> dict[str, tuple[int, int, int]]:
    """Measured ink colour of each end label (series name -> RGB)."""
    out: dict[str, tuple[int, int, int]] = {}
    for it in tl.of(wid, "end_label"):
        ink, _bg, cov = _img.ink_colour(arr, it.bbox)
        if cov > 0:
            out[" ".join(it.text.split())] = ink
    return out


def _estimate_hidden(mask: np.ndarray, xc: float, step: float, x_off: int, y_off: int) -> Optional[float]:
    """Row of a line vertex whose marker is covered by another series' marker.

    ``mask`` marks pixels of the series colour (region coordinates). The two line segments that meet at
    the vertex are straight: fit the centroid row of each column on both sides (outside the covering
    marker's 5.2 px ring) and extrapolate both fits to the vertex column; average what is available.
    """
    xc_r = xc - x_off
    near, far = 8.0, min(0.45 * step, 40.0)
    ests: list[float] = []
    for sgn in (-1, 1):
        cols = [int(round(xc_r + sgn * d)) for d in np.arange(near, far, 1.0)]
        pts = []
        for c in cols:
            if 0 <= c < mask.shape[1]:
                rows = np.nonzero(mask[:, c])[0]
                if 0 < len(rows) <= 12 and rows.max() - rows.min() <= len(rows) + 1:
                    pts.append((c, rows.mean()))
        if len(pts) >= 4:
            a, b = np.polyfit([p[0] for p in pts], [p[1] for p in pts], 1)
            ests.append(float(a * xc_r + b) + y_off)
    if not ests:
        return None
    if len(ests) == 2 and abs(ests[0] - ests[1]) > 6.0:  # the two fits disagree: not a clean vertex
        return None
    return float(np.mean(ests))


def measure_line_chart(arr: np.ndarray, tl: TextLayer, wid: str) -> Optional[LineChartMeas]:
    panel = tl.panel.get(wid)
    axis = calibrate_axis(tl, wid) if panel else None
    if axis is None:
        return None
    x0, x1 = plot_span(tl, wid, axis, panel)
    base = int(round(axis.row_of(axis.ticks[0][0])))
    # x labels: non-numeric ticks below the lowest y tick (numeric x labels would be right-aligned too)
    xl = sorted((i for i in tl.of(wid, "tick") if id(i) not in axis.label_ids and cy(i.bbox) > base),
                key=lambda i: cx(i.bbox))
    colours = end_label_colours(arr, tl, wid)
    words = {n: series_colour_name(c)[0] for n, c in colours.items()}
    problems: list[str] = []
    top_row = int(round(axis.row_of(axis.ticks[-1][0]))) - 12
    legend_bottom = max((i.bbox[3] for i in tl.of(wid, "legend")), default=0.0)
    y_a, y_b = max(0, top_row, int(legend_bottom) + 2), min(arr.shape[0], base + 8)
    region = arr[y_a:y_b, x0:x1]
    points: dict[str, list[Optional[PointMeas]]] = {}
    xs_lab = [cx(i.bbox) for i in xl]
    half_step = (np.median(np.diff(xs_lab)) / 2.0) if len(xs_lab) > 1 else 20.0
    for name, col in colours.items():
        # the glyph colour is only approximate (anti-aliasing): the exact flat colour of the line and
        # markers is the most frequent colour of the plot area that lies close to it
        close = _img.l1(region, col) <= 45
        if not close.any():
            points[name] = [None] * len(xs_lab)
            problems.append(f"no pixels of the colour of end label '{name}' in the plot area")
            continue
        vals, counts = np.unique(_img.pack(region[close]).ravel(), return_counts=True)
        ref = _img.unpack(int(vals[np.argmax(counts)]))
        m = _img.l1(region, ref) <= 24
        core = _img.erode(m, 4)
        comps = [c for c in _img.components(core) if len(c) <= 40]  # a marker core is ~16 px; swatches are larger
        found: list[tuple[float, float, int]] = []
        for comp in comps:
            cyy, cxx = comp[:, 0].mean(), comp[:, 1].mean()
            yy0, yy1 = int(max(0, cyy - 5)), int(min(m.shape[0], cyy + 6))
            xx0, xx1 = int(max(0, cxx - 5)), int(min(m.shape[1], cxx + 6))
            sub = m[yy0:yy1, xx0:xx1]
            gy, gx = np.mgrid[yy0:yy1, xx0:xx1]
            d2 = (gy - cyy) ** 2 + (gx - cxx) ** 2
            sel = sub & (d2 <= 4.7 ** 2)
            n = int(sel.sum())
            if n == 0:
                continue
            my = float(gy[sel].mean()) + y_a
            mx = float(gx[sel].mean()) + x0
            found.append((mx, my, n))
        pts: list[Optional[PointMeas]] = []
        for xc in xs_lab:
            near_pts = [f for f in found if abs(f[0] - xc) <= half_step * 0.8]
            if not near_pts:
                est = _estimate_hidden(m, xc, half_step * 2.0, x0, y_a)
                pts.append(None if est is None else PointMeas(x=xc, y=est + 0.5, value=axis.value_at(est + 0.5),
                                                              area=0, estimated=True))
                continue
            f = min(near_pts, key=lambda f: abs(f[0] - xc))
            pts.append(PointMeas(x=f[0], y=f[1] + 0.5, value=axis.value_at(f[1] + 0.5), area=f[2]))
        points[name] = pts
    return LineChartMeas(wid=wid, axis=axis, x_labels=[" ".join(i.text.split()) for i in xl],
                         x_centres=xs_lab, series_colour=colours, series_word=words, points=points,
                         problems=problems)


# --------------------------------------------------------------------------- lights, swatches
def light_colour(arr: np.ndarray, bbox) -> tuple[int, int, int]:
    """Colour at the centre of a status light (search region = the light's box)."""
    return _img.sample_colour(arr, cx(bbox), cy(bbox), 1)


def swatch_colour(arr: np.ndarray, bbox) -> tuple[int, int, int]:
    return _img.sample_colour(arr, cx(bbox), cy(bbox), 2)


def panel_is_empty(arr: np.ndarray, tl: TextLayer, wid: str) -> Optional[float]:
    """Fraction of non-background pixels in the panel body below the title (0 = nothing drawn).

    None if the panel or its title is missing from the text layer.
    """
    panel, title = tl.panel.get(wid), tl.title_item(wid)
    if panel is None or title is None:
        return None
    x0, y0, x1, y1 = panel
    body = (x0 + 8, title.bbox[3] + 8, x1 - 8, y1 - 8)
    a = _img.crop(arr, body)
    if a.size == 0:
        return None
    bg = _img.mode_colour(a)
    return float((_img.l1(a, bg) > 30).mean())
