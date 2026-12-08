"""KPI cards, tables and status panels."""
from __future__ import annotations

from dashguard.models import BBox, KpiCard, LightBox, StatusPanel, TableWidget, fmt_number
from dashguard.render.layout import Meta, Style, draw_panel
from dashguard.render.painter import MIN_PX, Painter
from dashguard.render.palette import hex_to_rgb, status_color


# --------------------------------------------------------------------------- KPI
def draw_kpi(p: Painter, w: KpiCard, box: BBox, style: Style, meta: Meta) -> None:
    pal = p.pal
    c = draw_panel(p, w, box, style)
    assert c is not None
    cap_px, unit_px = p.sz(13), p.sz(17)
    unit = w.unit.strip() if (w.unit.strip() and w.unit.strip() not in w.printed_text) else ""
    unit_w = p.measure(unit, unit_px, "bold")[0] + 8 if unit else 0
    cap, cpx = p.fit(w.caption, c.w, cap_px) if w.caption else ("", cap_px)
    delta_x = 16 if (w.delta_text and w.delta_text[:1] in "+-−") else 0
    delta, dpx = (p.fit(w.delta_text, c.w - delta_x, cap_px, "bold") if w.delta_text else ("", cap_px))
    small_h = (p.measure(cap, cpx)[1] + 4 if cap else 0) + (p.measure(delta, dpx, "bold")[1] + 4 if delta else 0)
    num_px = p.sz(min(max(c.h * 0.36, 26), 62, c.w * 0.2))
    while True:  # shrink the big number until the whole stack fits the card
        num, npx = p.fit(w.printed_text, c.w - unit_w, num_px, "bold", min_px=20)
        nh = p.measure(num, npx, "bold")[1]
        if nh + small_h <= c.h or num_px <= 20:
            break
        num_px -= 1
    y = c.y0 + max(0.0, (c.h - nh - small_h) / 2) - 2
    base = y + nh - p.descent(npx, "bold")
    nb = p.text(c.x0, base, num, npx, pal["ink"], "bold", va="baseline", role="kpi_value")
    if unit:
        p.text(nb[2] + 8, base, unit, unit_px, pal["ink2"], "bold", va="baseline", role="kpi_caption")
    y = nb[3] + 4
    if cap:
        cb = p.text(c.x0, y, cap, cpx, pal["ink2"], va="top", role="kpi_caption")
        y = cb[3] + 4
    if delta:
        if delta_x:
            up = w.delta_text[:1] == "+"
            cy = y + p.measure(delta, dpx, "bold")[1] / 2
            pts = [(c.x0, cy + 4), (c.x0 + 10, cy + 4), (c.x0 + 5, cy - 5)] if up else \
                  [(c.x0, cy - 4), (c.x0 + 10, cy - 4), (c.x0 + 5, cy + 5)]
            p.polygon(pts, pal["ink2"], z=3)
        p.text(c.x0 + delta_x, y, delta, dpx, pal["ink2"], "bold", va="top", role="kpi_caption")


# --------------------------------------------------------------------------- table
def draw_table(p: Painter, w: TableWidget, box: BBox, style: Style, meta: Meta) -> None:
    pal = p.pal
    c = draw_panel(p, w, box, style)
    assert c is not None
    ncol, nrow = len(w.columns), len(w.row_labels)
    row_h = min(max(c.h / (nrow + 1), 17), 42)

    def cell(r: int, j: int) -> str:
        row = w.cells[r] if r < len(w.cells) else []
        return row[j] if j < len(row) else ""

    def is_total(r: int) -> bool:
        return w.total_row and r == nrow - 1

    def natural_widths(px: float, head_px: float, pad: float) -> list[float]:
        nat = [max([p.measure(r, px, "bold" if is_total(i) else "normal")[0]
                    for i, r in enumerate(w.row_labels)] or [0]) + 2 * pad]
        for j in range(ncol):
            wmax = max([p.measure(w.columns[j], head_px, "bold")[0]] +
                       [p.measure(cell(r, j), px, "bold" if is_total(r) else "normal")[0] for r in range(nrow)])
            nat.append(wmax + 2 * pad)
        return nat

    # one uniform font size for the whole table: the largest that fits the panel width
    px = max(MIN_PX, min(p.sz(13), row_h * 0.6))
    while True:
        head_px = max(MIN_PX, px - 0.5)
        pad = 9
        nat = natural_widths(px, head_px, pad)
        if sum(nat) > c.w:
            pad = 6
            nat = natural_widths(px, head_px, pad)
        if sum(nat) <= c.w or px <= MIN_PX:
            break
        px = max(MIN_PX, px - 0.5)
    numeric = [any(r < len(w.cell_values) and j < len(w.cell_values[r]) and w.cell_values[r][j] is not None
                   for r in range(nrow)) for j in range(ncol)]
    total = sum(nat)
    if total <= c.w:
        widths = [n + (c.w - total) / len(nat) for n in nat]
    else:
        widths = [n * c.w / total for n in nat]
    xs = [c.x0]
    for wd in widths:
        xs.append(xs[-1] + wd)

    top = c.y0
    p.rect(c.x0, round(top), c.x1, round(top + row_h), pal["head_fill"], z=1)
    p.hline(c.x0, c.x1, round(top + row_h) - 1, pal["axis"], 1, z=2)
    for j in range(ncol):
        s, spx = p.fit(w.columns[j], widths[j + 1] - 2 * pad, head_px, "bold")
        ytxt = top + row_h / 2 + 0.5
        if numeric[j]:
            p.text(xs[j + 2] - pad, ytxt, s, spx, pal["ink2"], "bold", ha="right", role="table_header")
        else:
            p.text(xs[j + 1] + pad, ytxt, s, spx, pal["ink2"], "bold", role="table_header")
    for r in range(nrow):
        y0 = round(top + row_h * (r + 1))
        y1 = round(top + row_h * (r + 2))
        total_row = is_total(r)
        if total_row:
            p.rect(c.x0, y0, c.x1, y1, pal["total_fill"], z=1)
            p.hline(c.x0, c.x1, y0, pal["ink"], 2, z=2)
        elif r % 2 == 1:
            p.rect(c.x0, y0, c.x1, y1, pal["row_alt"], z=1)
        if not total_row and r < nrow - 1:
            p.hline(c.x0, c.x1, y1 - 1, pal["grid"], 1, z=2)
        weight = "bold" if total_row else "normal"
        ytxt = (y0 + y1) / 2 + 0.5
        s, spx = p.fit(w.row_labels[r], widths[0] - 2 * pad, px, weight)
        p.text(xs[0] + pad, ytxt, s, spx, pal["ink"], weight, role="table_row_label")
        for j in range(ncol):
            t = cell(r, j)
            if not t:
                continue
            s, spx = p.fit(t, widths[j + 1] - 2 * pad, px, weight)
            if numeric[j]:
                p.text(xs[j + 2] - pad, ytxt, s, spx, pal["ink"], weight, ha="right", role="table_cell")
            else:
                p.text(xs[j + 1] + pad, ytxt, s, spx, pal["ink"], weight, role="table_cell")


# --------------------------------------------------------------------------- status
def _fmt_value(v: float, unit: str) -> str:
    for d in range(4):
        if abs(v - round(v, d)) < 1e-9:
            break
    s = fmt_number(v, d)
    u = unit.strip()
    if not u:
        return s
    return s + u if u in ("%", "°C", "°") else f"{s} {u}"


def draw_light(p: Painter, cx: float, cy: float, d: float, state: str, color: str) -> BBox:
    """Status light: shape differs per state (circle / triangle / diamond) as a secondary cue."""
    ring = p.pal["light_ring"]
    r = d / 2
    if state == "warn":
        p.polygon([(cx, cy - r), (cx + r, cy + r - 1), (cx - r, cy + r - 1)], color, ring, 1.5, z=4)
    elif state == "alert":
        p.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], color, ring, 1.5, z=4)
    else:
        p.circle(cx, cy, r - 0.5, color, ring, 1.5, z=4)
    return (cx - r, cy - r, cx + r, cy + r)


def draw_status(p: Painter, w: StatusPanel, box: BBox, style: Style, meta: Meta) -> None:
    pal = p.pal
    c = draw_panel(p, w, box, style)
    assert c is not None
    rule_px = p.sz(12)
    rule, rpx = p.fit(w.rule_text, c.w, rule_px, max_lines=2) if w.rule_text else ("", rule_px)
    rule_h = p.measure(rule, rpx)[1] if rule else 0
    list_bottom = c.y1 - (rule_h + 10 if rule else 0)
    n = max(len(w.items), 1)
    avail = list_bottom - c.y0
    pitch = min(avail / n, 46)
    d = min(max(pitch * 0.56, 14), 26)
    name_px, val_px = p.sz(13.5), p.sz(13.5)
    start = c.y0 + max(0.0, (avail - pitch * n) / 2)
    vals = [_fmt_value(it.value, it.unit) for it in w.items]
    val_w = max((p.measure(v, val_px, "bold")[0] for v in vals), default=0.0)
    name_x = c.x0 + d + 14
    name_w = c.w - (d + 14) - val_w - 14
    for i, it in enumerate(w.items):
        cy = start + pitch * (i + 0.5)
        col = status_color(p.theme_name, it.drawn_state)
        lb = draw_light(p, c.x0 + d / 2 + 2, cy, d, it.drawn_state, col)
        meta.lights.append(LightBox(widget_id=w.id, item=it.name, bbox=tuple(float(v) for v in lb),
                                    drawn_state=it.drawn_state, color_rgb=hex_to_rgb(col)))
        name, npx = p.fit(it.name, name_w, name_px)
        p.text(name_x, cy + 0.5, name, npx, pal["ink"], role="status_name")
        p.text(c.x1, cy + 0.5, vals[i], val_px, pal["ink"], "bold", ha="right", role="status_value")
        if i < len(w.items) - 1:
            p.hline(c.x0, c.x1, round(start + pitch * (i + 1)), pal["grid"], 1, z=2)
    if rule:
        p.hline(c.x0, c.x1, round(list_bottom + 4), pal["grid"], 1, z=2)
        p.text(c.x0, c.y1 - rule_h, rule, rpx, pal["ink2"], va="top", role="rule")
