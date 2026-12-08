"""Bar and line charts.

Faithfulness rules (the renderer never repairs faults):
* bar geometry comes from ``drawn_values``, value text from ``printed_labels``;
* line colours come from ``series[i].color_key``, legend swatches from ``legend[i].color_key``;
* end labels are printed in the colour of the series they name.
"""
from __future__ import annotations

import math

from dashguard.models import (AxisCalibration, BarBox, BarChart, BBox, LineChart,
                              LinePointMeta, SwatchBox)
from dashguard.render.layout import (Content, Meta, Style, category_labels_height, draw_category_labels,
                                     draw_panel, plan_category_labels, snap, tick_strings)
from dashguard.render.painter import MIN_PX, Painter
from dashguard.render.palette import hex_to_rgb, series_color


def _axis_ticks(ticks: list[float], v_min: float, v_max: float) -> list[float]:
    ts = [t for t in ticks if v_min - 1e-9 <= t <= v_max + 1e-9]
    return ts or [v_min, v_max]


def _thin_labels(p: Painter, positions: list[float], px: float) -> set[int]:
    """Indices of tick labels to print so that no two overlap vertically (all, in normal specs)."""
    need = p.measure("0", px)[1] + 3
    keep, last = set(), None
    order = sorted(range(len(positions)), key=lambda i: positions[i])
    for i in order:
        if last is None or abs(positions[i] - last) >= need:
            keep.add(i)
            last = positions[i]
    return keep


def _overlap(a: BBox, b: BBox, margin: float = 1.5) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > -margin and min(a[3], b[3]) - max(a[1], b[1]) > -margin


def _axis_title_text(w) -> str:
    return w.y_label or w.unit


def _draw_axis_title(p: Painter, s: str, px: float, cx: float, cy: float, span: float) -> None:
    if not s:
        return
    text, tpx = p.fit(s, span, px)
    p.text(cx, cy, text, tpx, p.pal["ink2"], ha="center", va="center", rotation=90, role="axis_title")


# --------------------------------------------------------------------------- bars
def draw_bar(p: Painter, w: BarChart, box: BBox, style: Style, meta: Meta) -> BBox:
    """Draw a bar chart; returns the plot bbox."""
    c = draw_panel(p, w, box, style, annotation=w.annotation_text)
    assert c is not None
    return _bar_horizontal(p, w, c, style, meta) if w.horizontal else _bar_vertical(p, w, c, style, meta)


def _bar_vertical(p: Painter, w: BarChart, c: Content, style: Style, meta: Meta) -> BBox:
    pal = p.pal
    n = len(w.categories)
    y_max = max(w.y_max, 1e-9)
    ticks = _axis_ticks(w.y_ticks, 0.0, y_max)
    tick_px, val_px = p.sz(12), p.sz(12.5)
    tstr = tick_strings(ticks)
    tick_w = max(p.measure(s, tick_px)[0] for s in tstr)
    title = _axis_title_text(w)
    title_w = p.measure(title, p.sz(12))[1] + 6 if title else 0
    px0 = snap(c.x0 + title_w + tick_w + 10)
    px1 = snap(c.x1 - 4)
    band = (px1 - px0) / max(n, 1)
    # value labels: shrink to the band; if still too wide they are lifted in tiers (see below)
    labels = [s if (w.show_value_labels and s) else "" for s in (w.printed_labels + [""] * n)[:n]]
    lab_px, tiers = val_px, 1
    shown = [s for s in labels if s]
    if shown:
        while lab_px > MIN_PX and max(p.measure(s, lab_px, "bold")[0] for s in shown) > band - 4:
            lab_px -= 0.5
        tiers = min(3, max(1, math.ceil(max(p.measure(s, lab_px, "bold")[0] for s in shown) / band)))
    lab_h = p.measure("0", lab_px, "bold")[1]
    head = 8 if not shown else tiers * (lab_h + 2) + 6
    cat_px, rows, cat_txt = plan_category_labels(p, w.categories, band, p.sz(12.5))
    foot = category_labels_height(p, rows, cat_px) + 10
    py0, py1 = snap(c.y0 + head), snap(c.y1 - foot)
    py1 = max(py1, py0 + 20)
    span = py1 - py0

    def y_of(v: float) -> float:
        return py1 - min(max(v, 0.0), y_max) / y_max * span

    # gridlines, tick labels, baseline
    keep = _thin_labels(p, [y_of(t) for t in ticks], tick_px)
    for i, (t, s) in enumerate(zip(ticks, tstr)):
        ty = snap(y_of(t))
        if t > 1e-12:
            p.hline(px0, px1, ty, pal["grid"], 1, z=1)
        if i in keep:
            p.text(px0 - 8, ty + 0.5, s, tick_px, pal["ink2"], ha="right", role="tick")
    p.hline(px0, px1, py1, pal["axis"], 1, z=3)
    _draw_axis_title(p, title, p.sz(12), c.x0 + title_w / 2 - 1, (py0 + py1) / 2, span)
    # bars
    color = series_color(p.theme_name, w.color_key)
    bw = max(4, snap(min(band * style.bar_frac, 72)))
    centers, placed = [], []
    for i in range(n):
        cx = px0 + (i + 0.5) * band
        centers.append(cx)
        bx0 = snap(cx - bw / 2)
        top = snap(y_of(w.drawn_values[i])) if i < len(w.drawn_values) else py1
        p.rect(bx0, top, bx0 + bw, py1, color, z=2)
        meta.bars.append(BarBox(widget_id=w.id, index=i, category=w.categories[i],
                                bbox=(float(bx0), float(top), float(bx0 + bw), float(py1)),
                                drawn_value=float(w.drawn_values[i]) if i < len(w.drawn_values) else 0.0,
                                color_rgb=hex_to_rgb(color)))
        if labels[i]:  # lift the label above its neighbours' labels if the band is too narrow
            lw = p.measure(labels[i], lab_px, "bold")[0]
            lift = 0.0
            while any(_overlap((cx - lw / 2, top - 4 - lift - lab_h, cx + lw / 2, top - 4 - lift), b)
                      for b in placed):
                lift += lab_h + 2
            placed.append((cx - lw / 2, top - 4 - lift - lab_h, cx + lw / 2, top - 4 - lift))
            p.text(cx, top - 4 - lift, labels[i], lab_px, pal["ink"], "bold", ha="center", va="bottom",
                   role="bar_label", halo=pal["card"])
    draw_category_labels(p, cat_txt, centers, rows, cat_px, py1 + 8, pal["ink"], "tick", c.x0, c.x1)
    meta.axes.append(AxisCalibration(widget_id=w.id, px_at_min=float(py1), px_at_max=float(py0),
                                     v_min=0.0, v_max=float(y_max), horizontal=False))
    return (float(px0), float(py0), float(px1), float(py1))


def _bar_horizontal(p: Painter, w: BarChart, c: Content, style: Style, meta: Meta) -> BBox:
    pal = p.pal
    n = len(w.categories)
    y_max = max(w.y_max, 1e-9)
    ticks = _axis_ticks(w.y_ticks, 0.0, y_max)
    tick_px, val_px, cat_px = p.sz(12), p.sz(12.5), p.sz(12.5)
    tstr = tick_strings(ticks)
    labels = [s if (w.show_value_labels and s) else "" for s in (w.printed_labels + [""] * n)[:n]]
    lab_w = max((p.measure(s, val_px, "bold")[0] for s in labels if s), default=0.0)
    # category label column (shrinks to at most 36 % of the content width)
    cat_max = c.w * 0.36
    cat_full = max((p.measure(s, cat_px)[0] for s in w.categories), default=0.0)
    cat_col = min(cat_full, cat_max)
    px0 = snap(c.x0 + cat_col + 12)
    px1 = snap(c.x1 - (lab_w + 10 if lab_w else 6))
    title = _axis_title_text(w)
    title_h = p.measure(title, p.sz(12))[1] + 4 if title else 0
    tick_h = p.measure("0", tick_px)[1]
    py0 = snap(c.y0 + 4)
    py1 = snap(c.y1 - tick_h - 10 - title_h)
    py1 = max(py1, py0 + 20)
    span_x = px1 - px0
    band = (py1 - py0) / max(n, 1)

    def x_of(v: float) -> float:
        return px0 + min(max(v, 0.0), y_max) / y_max * span_x

    for i, (t, s) in enumerate(zip(ticks, tstr)):
        tx = snap(x_of(t))
        if t > 1e-12:
            p.vline(tx, py0, py1, pal["grid"], 1, z=1)
        p.text(tx + 0.5, py1 + 7, s, tick_px, pal["ink2"], ha="center", va="top", role="tick")
    p.vline(px0 - 1, py0, py1 + 1, pal["axis"], 1, z=3)
    if title:
        text, tpx = p.fit(title, span_x, p.sz(12))
        p.text((px0 + px1) / 2, c.y1 - title_h / 2 + 1, text, tpx, pal["ink2"], ha="center",
               role="axis_title")
    color = series_color(p.theme_name, w.color_key)
    bh = max(4, snap(min(band * style.bar_frac, 44)))
    for i in range(n):
        cy = py0 + (i + 0.5) * band
        by0 = snap(cy - bh / 2)
        right = snap(x_of(w.drawn_values[i])) if i < len(w.drawn_values) else px0
        p.rect(px0, by0, right, by0 + bh, color, z=2)
        meta.bars.append(BarBox(widget_id=w.id, index=i, category=w.categories[i],
                                bbox=(float(px0), float(by0), float(right), float(by0 + bh)),
                                drawn_value=float(w.drawn_values[i]) if i < len(w.drawn_values) else 0.0,
                                color_rgb=hex_to_rgb(color)))
        text, cpx = p.fit(w.categories[i], cat_col, cat_px)
        p.text(px0 - 9, cy, text, cpx, pal["ink"], ha="right", role="tick")
        if labels[i]:
            p.text(right + 6, cy, labels[i], val_px, pal["ink"], "bold", ha="left", role="bar_label",
                   halo=pal["card"])
    meta.axes.append(AxisCalibration(widget_id=w.id, px_at_min=float(px0), px_at_max=float(px1),
                                     v_min=0.0, v_max=float(y_max), horizontal=True))
    return (float(px0), float(py0), float(px1), float(py1))


# --------------------------------------------------------------------------- lines
def _draw_legend(p: Painter, w: LineChart, c: Content, meta: Meta) -> float:
    """Legend rows (swatch + name, in ``legend`` order). Returns the y below the legend."""
    pal = p.pal
    px = p.sz(12.5)
    sw, gap, row_gap = 14, 20, 6
    row_h = max(p.measure("Ag", px)[1], sw) + row_gap
    x, y = c.x0, c.y0
    for e in w.legend:
        name, npx = p.fit(e.name, c.w - sw - 8, px)
        tw = p.measure(name, npx)[0]
        if x > c.x0 and x + sw + 7 + tw > c.x1:
            x, y = c.x0, y + row_h
        color = series_color(p.theme_name, e.color_key)
        sy0 = y + (row_h - row_gap - sw) / 2
        p.rrect(x, sy0, x + sw, sy0 + sw, color, radius=3, z=2)
        meta.swatches.append(SwatchBox(widget_id=w.id, name=e.name,
                                       bbox=(float(x), float(sy0), float(x + sw), float(sy0 + sw)),
                                       color_rgb=hex_to_rgb(color)))
        p.text(x + sw + 7, sy0 + sw / 2, name, npx, pal["ink"], role="legend")
        x += sw + 7 + tw + gap
    return y + row_h


def _spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """Move label centres apart (keeping order) so neighbours are >= gap apart, inside [lo, hi]."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    pos = [ys[i] for i in order]
    for k in range(1, len(pos)):
        pos[k] = max(pos[k], pos[k - 1] + gap)
    over = pos[-1] - hi if pos else 0
    if over > 0:
        pos = [q - over for q in pos]
    for k in range(len(pos) - 2, -1, -1):
        pos[k] = min(pos[k], pos[k + 1] - gap)
    if pos and pos[0] < lo:  # not enough room: keep the order, let it run (never happens in specs)
        shift = lo - pos[0]
        pos = [q + shift for q in pos]
    out = [0.0] * len(ys)
    for k, i in enumerate(order):
        out[i] = pos[k]
    return out


def draw_line(p: Painter, w: LineChart, box: BBox, style: Style, meta: Meta) -> BBox:
    pal = p.pal
    c = draw_panel(p, w, box, style, annotation=w.annotation_text)
    assert c is not None
    y0_content = _draw_legend(p, w, c, meta) if w.legend else c.y0
    n = len(w.x_labels)
    y_min, y_max = w.y_min, max(w.y_max, w.y_min + 1e-9)
    ticks = _axis_ticks(w.y_ticks, y_min, y_max)
    tick_px = p.sz(12)
    tstr = tick_strings(ticks)
    tick_w = max(p.measure(s, tick_px)[0] for s in tstr)
    title = _axis_title_text(w)
    title_w = p.measure(title, p.sz(12))[1] + 6 if title else 0
    end_px = p.sz(13)
    end_w = 0.0
    if w.end_labels and w.series:
        end_w = min(max(p.measure(s.name, end_px, "bold")[0] for s in w.series), c.w * 0.27)
    px0 = snap(c.x0 + title_w + tick_w + 10)
    px1 = snap(c.x1 - (end_w + 14 if end_w else 8))
    inset = 14  # first/last point sit this far inside the plot edges
    step = (px1 - px0 - 2 * inset) / (n - 1) if n > 1 else float(px1 - px0)
    cat_px, rows, cat_txt = plan_category_labels(p, w.x_labels, step, p.sz(12.5))
    foot = category_labels_height(p, rows, cat_px) + 10
    py0, py1 = snap(y0_content + 8), snap(c.y1 - foot)
    py1 = max(py1, py0 + 20)
    span = py1 - py0

    def y_of(v: float) -> float:
        return py1 - (v - y_min) / (y_max - y_min) * span

    keep = _thin_labels(p, [y_of(t) for t in ticks], tick_px)
    for i, (t, s) in enumerate(zip(ticks, tstr)):
        ty = snap(y_of(t))
        if abs(t - y_min) > 1e-12:
            p.hline(px0, px1, ty, pal["grid"], 1, z=1)
        if i in keep:
            p.text(px0 - 8, ty + 0.5, s, tick_px, pal["ink2"], ha="right", role="tick")
    p.hline(px0, px1, py1, pal["axis"], 1, z=3)
    _draw_axis_title(p, title, p.sz(12), c.x0 + title_w / 2 - 1, (py0 + py1) / 2, span)
    centers = [px0 + inset + i * step for i in range(n)] if n > 1 else [(px0 + px1) / 2] * n
    draw_category_labels(p, cat_txt, centers, rows, cat_px, py1 + 8, pal["ink"], "tick", c.x0, c.x1)

    clip = (px0 - 8, py0 - 8, px1 + 8, py1 + 8)
    ends = []
    for s in w.series:
        color = series_color(p.theme_name, s.color_key)
        m = min(len(s.drawn_values), n)
        pts = [(centers[i], y_of(s.drawn_values[i])) for i in range(m)]
        if pts:
            p.polyline([q[0] for q in pts], [q[1] for q in pts], color, 2.8, z=3, clip=clip)
        for i, (x, y) in enumerate(pts):
            _marker(p, x, y, color, style.marker)
            meta.line_points.append(LinePointMeta(
                widget_id=w.id, series=s.name, index=i, xy=(float(x), float(y)),
                drawn_value=float(s.drawn_values[i]), color_rgb=hex_to_rgb(color)))
        ends.append((s, color, pts[-1] if pts else None))
    if w.end_labels:
        _end_labels(p, w, ends, px1, end_w, end_px, py0, py1, meta)
    meta.axes.append(AxisCalibration(widget_id=w.id, px_at_min=float(py1), px_at_max=float(py0),
                                     v_min=float(y_min), v_max=float(y_max), horizontal=False))
    return (float(px0), float(py0), float(px1), float(py1))


def _marker(p: Painter, x: float, y: float, color: str, kind: str) -> None:
    ring = p.pal["card"]
    if kind == "square":
        p.rect(x - 5, y - 5, x + 5, y + 5, ring, z=4)
        p.rect(x - 3.5, y - 3.5, x + 3.5, y + 3.5, color, z=5)
    else:
        p.circle(x, y, 5.2, ring, z=4)
        p.circle(x, y, 3.8, color, z=5)


def _end_labels(p: Painter, w: LineChart, ends, px1: float, end_w: float, end_px: float,
                py0: float, py1: float, meta: Meta) -> None:
    lh = p.measure("Ag", end_px, "bold")[1] + 2
    placed = [(s, col, pt) for s, col, pt in ends if pt is not None]
    ys = _spread([pt[1] for _, _, pt in placed], lh, py0 + lh / 2 - 6, py1 + 6)
    x_label = px1 + 10
    for (s, color, pt), ly in zip(placed, ys):
        if abs(ly - pt[1]) > 3:  # leader line from the line end to the displaced label
            p.thin_line((pt[0] + 6, pt[1]), (x_label - 3, ly), color, 1.2, z=2)
        text, tpx = p.fit(s.name, end_w, end_px, "bold")
        bb = p.text(x_label, ly, text, tpx, color, "bold", ha="left", role="end_label")
        meta.end_label_colors.append(SwatchBox(widget_id=w.id, name=s.name, bbox=bb,
                                               color_rgb=hex_to_rgb(color)))
