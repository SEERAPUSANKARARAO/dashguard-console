"""render_dashboard: spec -> deterministic PNG + RenderMeta."""
from __future__ import annotations

import hashlib
from pathlib import Path

import matplotlib as mpl

from dashguard.models import (BarChart, DashboardSpec, KpiCard, LineChart, RenderMeta, StatusPanel,
                              TableWidget, WidgetBox)
from dashguard.render.blocks import draw_kpi, draw_status, draw_table
from dashguard.render.charts import draw_bar, draw_line
from dashguard.render.layout import Meta, draw_header, draw_panel, make_style, widget_box
from dashguard.render.painter import RC, Painter


def render_dashboard(spec: DashboardSpec, out_path: str | Path) -> RenderMeta:
    """Render ``spec`` exactly as written (faults included) to ``out_path`` and return its metadata."""
    with mpl.rc_context(RC):
        p = Painter(spec)
        style = make_style(spec.theme.style_seed)
        meta = Meta()
        band_h = draw_header(p, spec)
        ordered = sorted(spec.widgets, key=lambda w: (w.grid.row, w.grid.col))
        for w in ordered:
            box = widget_box(spec, w, band_h + style.gap, style)
            plot_bbox = None
            p.widget_id = w.id
            if w.blank:  # BLANK_PANEL fault: frame + title only
                draw_panel(p, w, box, style, with_content=False)
            elif isinstance(w, KpiCard):
                draw_kpi(p, w, box, style, meta)
            elif isinstance(w, BarChart):
                plot_bbox = draw_bar(p, w, box, style, meta)
            elif isinstance(w, LineChart):
                plot_bbox = draw_line(p, w, box, style, meta)
            elif isinstance(w, TableWidget):
                draw_table(p, w, box, style, meta)
            elif isinstance(w, StatusPanel):
                draw_status(p, w, box, style, meta)
            else:  # pragma: no cover - the Widget union is closed
                raise TypeError(f"unsupported widget {type(w).__name__}")
            meta.widgets.append(WidgetBox(widget_id=w.id, bbox=box, plot_bbox=plot_bbox))
        p.widget_id = None
        png = p.to_png_bytes()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    return RenderMeta(
        spec_id=spec.spec_id,
        spec_pixel_hash=spec.pixel_hash(),
        image_sha256=hashlib.sha256(png).hexdigest(),
        width=spec.canvas.width,
        height=spec.canvas.height,
        texts=p.items,
        widgets=meta.widgets,
        axes=meta.axes,
        bars=meta.bars,
        line_points=meta.line_points,
        lights=meta.lights,
        swatches=meta.swatches,
        end_label_colors=meta.end_label_colors,
    )
