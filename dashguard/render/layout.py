"""Grid placement, panel chrome (frame, title, annotation) and helpers shared by the widgets."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from dashguard.models import (AxisCalibration, BarBox, BBox, DashboardSpec, LightBox,
                              LinePointMeta, SwatchBox, WidgetBase, WidgetBox, fmt_number)
from dashguard.render.painter import MIN_PX, Painter

PAGE_MARGIN = 20
PAD = 14  # inner padding of a panel


@dataclass
class Style:
    """Cosmetic variation driven by ``theme.style_seed`` (never changes colours or content)."""

    radius: float = 8.0
    gap: int = 16
    bar_frac: float = 0.6
    marker: str = "circle"


def make_style(seed: int) -> Style:
    if seed == 0:
        return Style()
    rng = np.random.default_rng(seed)
    return Style(
        radius=float(rng.choice([4.0, 8.0, 12.0])),
        gap=int(rng.choice([12, 14, 16, 18])),
        bar_frac=float(rng.choice([0.5, 0.56, 0.62, 0.68])),
        marker=str(rng.choice(["circle", "square"])),
    )


@dataclass
class Meta:
    """Geometry collected while drawing (texts live on the Painter)."""

    widgets: list[WidgetBox] = field(default_factory=list)
    axes: list[AxisCalibration] = field(default_factory=list)
    bars: list[BarBox] = field(default_factory=list)
    line_points: list[LinePointMeta] = field(default_factory=list)
    lights: list[LightBox] = field(default_factory=list)
    swatches: list[SwatchBox] = field(default_factory=list)
    end_label_colors: list[SwatchBox] = field(default_factory=list)


@dataclass
class Content:
    """Interior of a panel below its header."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0


def widget_box(spec: DashboardSpec, w: WidgetBase, top: float, style: Style) -> BBox:
    """Panel rectangle (integer pixels) of a widget on the spec grid, below the header band."""
    x_lo, x_hi = PAGE_MARGIN, spec.canvas.width - PAGE_MARGIN
    y_lo, y_hi = top, spec.canvas.height - PAGE_MARGIN
    g = style.gap
    cw = (x_hi - x_lo - g * (spec.grid_cols - 1)) / spec.grid_cols
    ch = (y_hi - y_lo - g * (spec.grid_rows - 1)) / spec.grid_rows
    gp = w.grid
    x0 = x_lo + gp.col * (cw + g)
    y0 = y_lo + gp.row * (ch + g)
    x1 = x0 + gp.col_span * cw + (gp.col_span - 1) * g
    y1 = y0 + gp.row_span * ch + (gp.row_span - 1) * g
    return (float(round(x0)), float(round(y0)), float(round(x1)), float(round(y1)))


def draw_header(p: Painter, spec: DashboardSpec) -> float:
    """Dashboard header band: title + subtitle. Returns the band height (px)."""
    pal = p.pal
    x_text = 62
    avail = p.W - x_text - 28
    title, tpx = p.fit(spec.title, avail, p.sz(27), "bold", max_lines=2)
    sub, spx = (p.fit(spec.subtitle, avail, p.sz(14.5), "normal") if spec.subtitle else ("", 0))
    th = p.measure(title, tpx, "bold")[1]
    sh = p.measure(sub, spx)[1] if sub else 0
    band_h = round(14 + th + (6 + sh if sub else 0) + 14)
    p.rect(0, 0, p.W, band_h, pal["band"], z=1)
    p.hline(0, p.W, band_h, pal["border"], 1, z=1)
    # logo mark: four neutral bars (decoration, no text)
    cy = band_h / 2
    for i, hh in enumerate((10, 18, 13, 22)):
        x = 26 + i * 7
        p.rect(x, round(cy + 11 - hh), x + 4, round(cy + 11), pal["band_ink"], z=2)
    p.widget_id = None
    p.text(x_text, 14, title, tpx, pal["band_ink"], "bold", va="top", role="header")
    if sub:
        p.text(x_text, 14 + th + 6, sub, spx, pal["band_ink2"], va="top", role="header")
    return float(band_h)


def draw_panel(p: Painter, w: WidgetBase, box: BBox, style: Style,
               annotation: Optional[str] = None, with_content: bool = True) -> Optional[Content]:
    """Draw panel frame + title (+ annotation). Returns the content area, or None for blank panels."""
    pal = p.pal
    x0, y0, x1, y1 = box
    p.rrect(x0, y0, x1, y1, pal["card"], pal["border"], pal["border_px"], style.radius, z=1)
    avail = x1 - x0 - 2 * PAD
    ann = annotation if (annotation and with_content) else None
    ann_px = p.sz(13)
    ann_w = p.measure(ann, ann_px, "bold")[0] if ann else 0
    title_px = p.sz(15.5)
    natural = p.measure(w.title, title_px, "bold")[0]
    same_row = bool(ann) and natural + ann_w + 18 <= avail
    title_w = avail - (ann_w + 18 if same_row else 0)
    title, tpx = p.fit(w.title, title_w, title_px, "bold", max_lines=2)
    p.widget_id = w.id
    tb = p.text(x0 + PAD, y0 + 11, title, tpx, pal["ink"], "bold", va="top", role="title")
    if same_row:
        p.text(x1 - PAD, (tb[1] + tb[3]) / 2, ann, ann_px, pal["ink2"], "bold", ha="right",
               role="annotation")
    y = round(tb[3]) + 7
    if not with_content:
        return None
    p.hline(x0 + PAD, x1 - PAD, y, pal["grid"], 1, z=2)
    y += 8
    if ann and not same_row:
        text, apx = p.fit(ann, avail, ann_px, "bold")
        ab = p.text(x0 + PAD, y, text, apx, pal["ink2"], "bold", va="top", role="annotation")
        y = round(ab[3]) + 6
    return Content(x0 + PAD, y, x1 - PAD, y1 - PAD)


def tick_strings(ticks: list[float]) -> list[str]:
    """Format ticks with the smallest number of decimals that represents all of them."""
    for d in range(4):
        if all(abs(t - round(t, d)) < 1e-9 for t in ticks):
            return [fmt_number(t, d) for t in ticks]
    return [fmt_number(t, 3) for t in ticks]


def plan_category_labels(p: Painter, labels: list[str], band_w: float, base_px: float):
    """Pick (px, rows, texts) so category labels never overlap: shrink, then stagger on 2 rows."""
    def need(px: float) -> float:
        return max((p.measure(s, px)[0] for s in labels), default=0.0)

    px = base_px
    while px > MIN_PX and need(px) > band_w - 6:
        px -= 0.5
    if need(px) <= band_w - 6:
        return px, 1, list(labels)
    px = base_px
    while px > MIN_PX and need(px) > 2 * band_w - 8:
        px -= 0.5
    return px, 2, [p._ellipsize(s, 2 * band_w - 8, px, "normal") for s in labels]


def draw_category_labels(p: Painter, labels: list[str], centers: list[float], rows: int, px: float,
                         y_top: float, color: str, role: str, x_lo: float, x_hi: float) -> None:
    """Centre labels under their marks, nudged sideways so none leaves [x_lo, x_hi]."""
    lh = p.measure("Ag", px)[1]
    for i, (s, cx) in enumerate(zip(labels, centers)):
        if s:
            half = p.measure(s, px)[0] / 2
            cx = min(max(cx, x_lo + half), x_hi - half)
            p.text(cx, y_top + (i % rows) * (lh + 2), s, px, color, ha="center", va="top", role=role)


def category_labels_height(p: Painter, rows: int, px: float) -> float:
    lh = p.measure("Ag", px)[1]
    return rows * lh + (rows - 1) * 2


def snap(v: float) -> int:
    return int(round(v))
