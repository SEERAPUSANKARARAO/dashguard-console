# dashguard.render

Turns a `DashboardSpec` into a deterministic PNG plus a full `RenderMeta` (text layer, boxes, axis
calibration, bar/line/light/swatch geometry).

```python
from dashguard.render import render_dashboard, COLOR_NAMES, STATUS_COLOR_NAMES
meta = render_dashboard(spec, "images/<spec_id>.png")   # -> RenderMeta
```

Run the tests with `python3 -m pytest tests/render -q` (about 30 s; `test_sweep.py` renders 60 specs
from `dashguard.scenario` and checks overlap, containment, untruncated text and bar calibration). Render a gallery of hand-made
fixtures for eyeballing with `python3 tests/render/make_gallery.py [out_dir] [name filter...]`.

## How it works
* Matplotlib Agg, `Figure` + `FigureCanvasAgg` (no pyplot state), DejaVu Sans / Bold loaded from
  matplotlib's bundled files only. One full-canvas axes whose data units are image pixels
  (origin top-left), so every box in `RenderMeta` is an image coordinate by construction.
* PNG is written through Pillow from the RGB buffer: fixed compression, no ancillary chunks.
  Same spec gives the same bytes (tested in-process and across processes).
  `image_sha256` is the sha256 of the file bytes.
* Layout: header band (title, subtitle) + spec grid of rounded panels (title, optional annotation).
  Equal grid rows/cols. All text is measured before it is drawn (`Painter.fit`): shrink to a floor,
  then wrap titles to two lines, then ellipsize. Tables use one uniform font size (largest that fits). Category/x labels shrink, then stagger on two rows;
  bar value labels shrink, then lift in tiers; line end labels are spread apart with leader lines.

## Faithfulness (the renderer never repairs faults)
Bars use `drawn_values`, value text uses `printed_labels`; line colours use `series[i].color_key`,
swatches use `legend[i].color_key`, end labels are printed in the series colour; light colour comes
from `drawn_state` (shape also differs per state: circle ok, triangle warn, diamond alert; the state
is never printed); `blank=True` draws frame + title only (no `plot_bbox`, bars, axes, extra texts).

## Palette (`palette.py`)
`COLOR_NAMES[theme][slot]` -> `blue, orange, pink, cyan` for `s1..s4` in every theme;
`STATUS_COLOR_NAMES = {ok: green, warn: amber, alert: red}`. Hex values differ per theme (`THEMES`).
`style_seed` varies corner radius, panel gap, bar width and marker shape only; it never changes
which colour a slot has, so the names stay valid. Series/status colours are pairwise distinct
(Delta E >= 30 within a theme, tested) and series colours have >= 3:1 contrast on the card.

## Meta conventions
* `TextItem.role`: `header, title, annotation, kpi_value, kpi_caption` (caption, unit and delta
  text), `bar_label, tick` (axis ticks, category and x labels), `axis_title, legend, end_label,
  table_header, table_row_label, table_cell, status_name, status_value, rule`.
* A wrapped title is one item with the original string (spaces, no newline) and a two-line bbox.
  An ellipsized string (last resort) is recorded as printed, with the `...` character.
* Text bbox = matplotlib layout box (a little taller than the glyph ink). Rotated axis titles use
  their axis-aligned box.
* `AxisCalibration`: vertical charts `px_at_min` = baseline row, `px_at_max` = plot top;
  horizontal charts `px_at_min` = baseline column, `px_at_max` = plot right. Bars are snapped to
  whole pixels, so value from pixels is exact within 0.5 px.
* `BarBox.bbox` is the drawn rectangle; a bar above `y_max` is clamped to the plot top (its
  `drawn_value` keeps the spec value). `end_label_colors[i].bbox` is the label text box and
  `color_rgb` the exact text colour.

## Limits
* Panels are equal-sized grid cells; very dense specs (> 10 widgets, > 12 categories) shrink text to
  11.5 px and then stagger/ellipsize rather than overflow.
* Overlapping markers of different series can hide each other (no jitter by design).
* Byte-identity is guaranteed for one environment (same matplotlib, FreeType, Pillow/zlib).
