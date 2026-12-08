"""Blind text-only pack: the dashboard's printed strings as plain structured text.

Used for the ``text_layer`` condition (a text-only model sees what OCR would give it) to measure
how much of the benchmark is solvable without looking at pixels, per fault type.

The dump is built from ``render_meta/<spec_id>.json`` (``RenderMeta.texts`` plus widget/bar frames
for grouping only) and contains ONLY strings printed on the dashboard plus fixed structural words
(``STRUCTURAL_WORDS``). It never contains geometry (coordinates, sizes, bar heights), colours,
widget ids, fault records or reference answers. Positions are used solely to order text in a
data-independent way: reading order of panels, left-to-right bars, rows of a table. Labels whose
position depends on the data (value labels above bars, line-end series labels) are ordered by
category / series order, never by their pixel position, so rank information cannot leak.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Union

from dashguard.io import dump_json, read_jsonl, write_jsonl
from dashguard.models import BlindItem, RenderMeta, Task, TextItem

# Fixed words/phrases the builder itself adds (everything else is printed text).
_STRUCT_LINES = {
    "title": "DASHBOARD TEXT LAYER (printed strings, grouped by panel, reading order)",
    "header": "HEADER",
    "panel": "PANEL",
    "untitled": "(untitled panel)",
    "empty": "(no other text printed in this panel)",
    "value": "value",
    "caption": "caption",
    "annotation": "annotation",
    "axis_title": "axis title",
    "legend": "legend entries",
    "end_labels": "series names printed at line ends",
    "table_cols": "table columns",
    "table_row": "row",
    "bars": "bars (category: printed value label)",
    "bar_cats": "bar categories",
    "ticks_x": "x-axis labels",
    "ticks_y": "y-axis tick labels",
    "ticks": "axis labels",
    "items": "items (name: value)",
    "rule": "rule",
    "text": "text",
    "no_label": "no label",
}
STRUCTURAL_WORDS: frozenset[str] = frozenset(
    w for phrase in _STRUCT_LINES.values() for w in re.findall(r"[a-z0-9]+", phrase.lower())
)

_ROW_TOL = 40.0  # px: panels whose top edges are this close share a reading row


class TextLayerItem(BlindItem):
    """A BlindItem plus the text layer of its dashboard (the only extra field)."""

    text_layer: str


def _yc(t: TextItem) -> float:
    return (t.bbox[1] + t.bbox[3]) / 2.0


def _xc(t: TextItem) -> float:
    return (t.bbox[0] + t.bbox[2]) / 2.0


def _h(t: TextItem) -> float:
    return max(1.0, t.bbox[3] - t.bbox[1])


def _reading_order(items: list[TextItem]) -> list[TextItem]:
    """Top-to-bottom lines (rows clustered by y), left-to-right within a line."""
    out: list[TextItem] = []
    rows: list[list[TextItem]] = []
    for t in sorted(items, key=lambda t: (_yc(t), _xc(t))):
        if rows and abs(_yc(t) - _yc(rows[-1][0])) <= 0.6 * _h(t):
            rows[-1].append(t)
        else:
            rows.append([t])
    for r in rows:
        out.extend(sorted(r, key=_xc))
    return out


def _line(label: str, texts: list[str]) -> str:
    return f"  {label}: " + " | ".join(texts)


def _order_widgets(meta: RenderMeta) -> list[str]:
    boxes = sorted(meta.widgets, key=lambda w: (w.bbox[1], w.bbox[0]))
    rows: list[list] = []
    for w in boxes:
        if rows and abs(w.bbox[1] - rows[-1][0].bbox[1]) <= _ROW_TOL:
            rows[-1].append(w)
        else:
            rows.append([w])
    order = [w.widget_id for r in rows for w in sorted(r, key=lambda w: w.bbox[0])]
    seen = set(order)
    for t in meta.texts:  # widgets that have text but no frame (should not happen)
        if t.widget_id and t.widget_id not in seen:
            order.append(t.widget_id)
            seen.add(t.widget_id)
    return order


def _table_block(by_role: dict[str, list[TextItem]]) -> list[str]:
    headers = sorted(by_role.get("table_header", []), key=_xc)
    rowlabels = sorted(by_role.get("table_row_label", []), key=_yc)
    cells = by_role.get("table_cell", [])
    lines: list[str] = []
    if headers:
        lines.append(_line(_STRUCT_LINES["table_cols"], [t.text for t in headers]))
    rows: list[tuple[Optional[str], list[TextItem]]] = []
    if rowlabels:
        buckets: dict[int, list[TextItem]] = {i: [] for i in range(len(rowlabels))}
        for c in cells:
            j = min(range(len(rowlabels)), key=lambda i: abs(_yc(rowlabels[i]) - _yc(c)))
            buckets[j].append(c)
        rows = [(rowlabels[i].text, buckets[i]) for i in range(len(rowlabels))]
    elif cells:
        grouped: list[list[TextItem]] = []
        for c in sorted(cells, key=lambda t: (_yc(t), _xc(t))):
            if grouped and abs(_yc(c) - _yc(grouped[-1][0])) <= 0.6 * _h(c):
                grouped[-1].append(c)
            else:
                grouped.append([c])
        rows = [(None, g) for g in grouped]
    for label, cs in rows:
        cells_txt = [c.text for c in sorted(cs, key=_xc)]
        lines.append(f"  {_STRUCT_LINES['table_row']}: " + " | ".join(([label] if label else []) + cells_txt))
    return lines


def _bar_block(meta: RenderMeta, wid: str, labels: list[TextItem]) -> tuple[list[str], list[str]]:
    """(lines, categories) pairing printed bar labels with categories in bar order."""
    bars = sorted((b for b in meta.bars if b.widget_id == wid), key=lambda b: b.index)
    horizontal = any(a.horizontal for a in meta.axes if a.widget_id == wid)
    if not bars:
        key = _yc if horizontal else _xc
        return ([_line(_STRUCT_LINES["bars"], [t.text for t in sorted(labels, key=key)])] if labels else []), []
    cats = [b.category for b in bars]
    paired: dict[int, str] = {}
    for t in labels:
        c = _yc(t) if horizontal else _xc(t)
        for i, b in enumerate(bars):
            lo, hi = (b.bbox[1], b.bbox[3]) if horizontal else (b.bbox[0], b.bbox[2])
            if lo - 2 <= c <= hi + 2:
                paired[i] = t.text
                break
    if paired:
        return ([f"  {_STRUCT_LINES['bars']}:"]
                + [f"    {cats[i]}: {paired.get(i, _STRUCT_LINES['no_label'])}" for i in range(len(bars))]), cats
    return [_line(_STRUCT_LINES["bar_cats"], cats)], cats


def _status_block(by_role: dict[str, list[TextItem]]) -> list[str]:
    names = sorted(by_role.get("status_name", []), key=_yc)
    values = by_role.get("status_value", [])
    if not names and not values:
        return []
    lines = [f"  {_STRUCT_LINES['items']}:"]
    used: set[int] = set()
    for n in names:
        match: Optional[TextItem] = None
        if values:
            j = min(range(len(values)), key=lambda i: abs(_yc(values[i]) - _yc(n)))
            if abs(_yc(values[j]) - _yc(n)) <= _h(n) and j not in used:
                match = values[j]
                used.add(j)
        lines.append(f"    {n.text}: {match.text}" if match else f"    {n.text}")
    for i, v in enumerate(values):
        if i not in used:
            lines.append(f"    {v.text}")
    return lines


def _ticks_block(ticks: list[TextItem], skip: set[str]) -> list[str]:
    ticks = [t for t in ticks if t.text not in skip]
    if not ticks:
        return []
    if len(ticks) >= 4:
        rows: dict[int, list[TextItem]] = {}
        for t in ticks:
            rows.setdefault(round(_yc(t) / 6.0), []).append(t)
        best = max(rows.values(), key=len)
        if len(best) >= 3 and len(best) < len(ticks):
            rest = [t for t in ticks if t not in best]
            return [_line(_STRUCT_LINES["ticks_x"], [t.text for t in sorted(best, key=_xc)]),
                    _line(_STRUCT_LINES["ticks_y"], [t.text for t in sorted(rest, key=_yc)])]
    return [_line(_STRUCT_LINES["ticks"], [t.text for t in _reading_order(ticks)])]


def _series_order(meta: RenderMeta, wid: str) -> list[str]:
    seen: list[str] = []
    for p in meta.line_points:
        if p.widget_id == wid and p.series not in seen:
            seen.append(p.series)
    return seen


def _widget_lines(meta: RenderMeta, wid: str, texts: list[TextItem]) -> list[str]:
    title = [t for t in texts if t.role == "title"]
    rest = [t for t in texts if t.role != "title"]
    by_role: dict[str, list[TextItem]] = {}
    for t in rest:
        by_role.setdefault(t.role, []).append(t)
    head = f"{_STRUCT_LINES['panel']}: " + (title[0].text if title else _STRUCT_LINES["untitled"])
    lines = [head]
    body: list[str] = []
    handled = {"kpi_value", "kpi_caption", "annotation", "axis_title", "legend", "end_label",
               "table_header", "table_row_label", "table_cell", "bar_label", "tick",
               "status_name", "status_value", "rule"}
    for role, label in (("kpi_value", "value"), ("kpi_caption", "caption"),
                        ("annotation", "annotation"), ("axis_title", "axis_title")):
        for t in _reading_order(by_role.get(role, [])):
            body.append(f"  {_STRUCT_LINES[label]}: {t.text}")
    if by_role.get("legend"):
        body.append(_line(_STRUCT_LINES["legend"], [t.text for t in _reading_order(by_role["legend"])]))
    if by_role.get("end_label"):
        order = _series_order(meta, wid)
        ends = sorted(by_role["end_label"],
                      key=lambda t: (order.index(t.text) if t.text in order else len(order), t.text))
        body.append(_line(_STRUCT_LINES["end_labels"], [t.text for t in ends]))
    body.extend(_table_block(by_role))
    bar_lines, cats = _bar_block(meta, wid, by_role.get("bar_label", []))
    body.extend(bar_lines)
    body.extend(_ticks_block(by_role.get("tick", []), set(cats)))
    body.extend(_status_block(by_role))
    for t in _reading_order(by_role.get("rule", [])):
        body.append(f"  {_STRUCT_LINES['rule']}: {t.text}")
    for role in sorted(r for r in by_role if r not in handled):
        for t in _reading_order(by_role[role]):
            body.append(f"  {_STRUCT_LINES['text']}: {t.text}")
    return lines + (body or [f"  {_STRUCT_LINES['empty']}"])


def build_text_layer(meta: RenderMeta) -> str:
    """Plain structured text of everything printed on the dashboard (see module docstring)."""
    out = [_STRUCT_LINES["title"], f"{_STRUCT_LINES['header']}:"]
    header = [t for t in meta.texts if t.widget_id is None]
    for t in _reading_order(header):
        out.append(f"  {t.text}")
    for wid in _order_widgets(meta):
        out.extend(_widget_lines(meta, wid, [t for t in meta.texts if t.widget_id == wid]))
    return "\n".join(out)


def export_text_layer_pack(dataset_dir: Union[str, Path], out_dir: Union[str, Path]) -> Path:
    """Write ``out_dir/questions.jsonl`` (TextLayerItem per task) from a dataset directory.

    Reads ``dataset_dir/tasks.jsonl`` and ``dataset_dir/render_meta/<spec_id>.json``. The pack has
    no images (``image`` is empty) and no hidden fields. Pass ``out_dir`` as ``blind_dir`` to
    ``run_eval(..., condition="text_layer")``. Returns ``out_dir``.
    """
    dataset_dir, out_dir = Path(dataset_dir), Path(out_dir)
    tasks = list(read_jsonl(dataset_dir / "tasks.jsonl", Task))
    layers: dict[str, str] = {}
    missing: list[str] = []
    for spec_id in dict.fromkeys(t.spec_id for t in tasks):
        p = dataset_dir / "render_meta" / f"{spec_id}.json"
        if not p.exists():
            missing.append(spec_id)
            continue
        layers[spec_id] = build_text_layer(RenderMeta.model_validate_json(p.read_text(encoding="utf-8")))
    if missing:
        raise FileNotFoundError(
            f"render_meta missing for {len(missing)} spec(s) in {dataset_dir / 'render_meta'}: "
            + ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
        )
    items = [
        TextLayerItem(task_id=t.task_id, image="", question=t.question, answer_kind=t.answer.kind,
                      options=t.answer.options, text_layer=layers[t.spec_id])
        for t in tasks
    ]
    write_jsonl(out_dir / "questions.jsonl", items)
    dump_json(out_dir / "pack_meta.json", {"kind": "text_layer_pack", "n_items": len(items),
                                            "n_specs": len(layers)})
    return out_dir


def load_text_layer_pack(pack_dir: Union[str, Path]) -> dict[str, str]:
    """task_id -> text layer from a pack written by ``export_text_layer_pack``."""
    out: dict[str, str] = {}
    for item in read_jsonl(Path(pack_dir) / "questions.jsonl", TextLayerItem):
        out[item.task_id] = item.text_layer
    return out
