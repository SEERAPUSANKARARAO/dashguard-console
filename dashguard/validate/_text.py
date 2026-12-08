"""Text-layer helpers: everything here reads ``RenderMeta.texts`` only (strings, roles, boxes).

The text layer is treated as what the renderer printed. Numbers, tables, annotations, status rules
and the panel structure are re-parsed here from strings and positions; no spec value is consulted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from dashguard.models import RenderMeta, TextItem

_NUM = re.compile(r"[-+−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-+−]?\d+(?:\.\d+)?")
_PURE = re.compile(r"^[-+−]?\d{1,3}(?:,\d{3})*(?:\.\d+)?%?$|^[-+−]?\d+(?:\.\d+)?%?$")


def norm(s: str) -> str:
    """Whitespace-collapsed, case-folded string (how titles and labels are compared)."""
    return " ".join(str(s).split()).casefold()


def parse_num(text: str) -> Optional[float]:
    """First number in ``text`` (thousands separators, sign, decimals), else None."""
    m = _NUM.search(text)
    if not m:
        return None
    return float(m.group(0).replace(",", "").replace("−", "-"))


def parse_pure(text: str) -> Optional[float]:
    """Number if the whole string is one number (tick labels), else None."""
    t = text.strip()
    if not _PURE.match(t):
        return None
    return float(t.replace(",", "").replace("%", "").replace("−", "-"))


def decimals(text: str) -> int:
    m = _NUM.search(text)
    return len(m.group(0).split(".")[1]) if m and "." in m.group(0) else 0


def has_magnitude_suffix(text: str) -> bool:
    return re.search(r"\d\s?[kKmMbB]\b", text) is not None


def cx(b) -> float:
    return (b[0] + b[2]) / 2.0


def cy(b) -> float:
    return (b[1] + b[3]) / 2.0


def overlap1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


class TextLayer:
    """Index over ``meta.texts``."""

    def __init__(self, meta: RenderMeta):
        self.meta = meta
        self.items: list[TextItem] = list(meta.texts)
        self.by_widget: dict[Optional[str], list[TextItem]] = {}
        for it in self.items:
            self.by_widget.setdefault(it.widget_id, []).append(it)
        self.panel = {w.widget_id: w.bbox for w in meta.widgets}

    def of(self, wid: str, *roles: str) -> list[TextItem]:
        return [i for i in self.by_widget.get(wid, []) if not roles or i.role in roles]

    def title_item(self, wid: str) -> Optional[TextItem]:
        t = self.of(wid, "title")
        return t[0] if t else None

    def title(self, wid: str) -> str:
        t = self.title_item(wid)
        return " ".join(t.text.split()) if t else ""

    def widget_ids(self) -> list[str]:
        return [w.widget_id for w in self.meta.widgets]

    def wids_by_title(self, title: str) -> list[str]:
        n = norm(title)
        return [w for w in self.widget_ids() if norm(self.title(w)) == n]

    def titles(self) -> list[str]:
        return [self.title(w) for w in self.widget_ids() if self.title(w)]

    def all_strings(self) -> set[str]:
        return {norm(i.text) for i in self.items}


# --------------------------------------------------------------------------- tables
@dataclass
class TableView:
    wid: str
    headers: list[TextItem]  # left to right
    rows: list[TextItem]  # row label items, top to bottom
    cells: dict[tuple[int, int], TextItem] = field(default_factory=dict)  # (row, col) -> item
    total_row: Optional[int] = None

    def col_index(self, header: str) -> list[int]:
        n = norm(header)
        return [j for j, h in enumerate(self.headers) if norm(h.text) == n]

    def row_index(self, label: str) -> list[int]:
        n = norm(label)
        return [i for i, r in enumerate(self.rows) if norm(r.text) == n]

    def value(self, r: int, c: int) -> Optional[float]:
        it = self.cells.get((r, c))
        return parse_num(it.text) if it is not None and not has_magnitude_suffix(it.text) else None

    def column(self, c: int, skip_total: bool = True) -> list[Optional[float]]:
        return [self.value(r, c) for r in range(len(self.rows)) if not (skip_total and r == self.total_row)]


def table_view(tl: TextLayer, wid: str) -> Optional[TableView]:
    """Rebuild a table from its text items: rows by y-centre of the row labels, columns by the
    horizontal overlap between a cell and the column header (cells share the header's alignment edge)."""
    heads = sorted(tl.of(wid, "table_header"), key=lambda i: i.bbox[0])
    rows = sorted(tl.of(wid, "table_row_label"), key=lambda i: cy(i.bbox))
    cells = tl.of(wid, "table_cell")
    if not heads or not rows:
        return None
    tv = TableView(wid=wid, headers=heads, rows=rows)
    for it in cells:
        ri = min(range(len(rows)), key=lambda i: abs(cy(rows[i].bbox) - cy(it.bbox)))
        if abs(cy(rows[ri].bbox) - cy(it.bbox)) > 0.8 * (rows[ri].bbox[3] - rows[ri].bbox[1]):
            continue
        ov = [overlap1d(it.bbox[0], it.bbox[2], h.bbox[0], h.bbox[2]) for h in heads]
        if max(ov) <= 0:
            ci = min(range(len(heads)), key=lambda j: abs(cx(heads[j].bbox) - cx(it.bbox)))
        else:
            ci = max(range(len(heads)), key=lambda j: ov[j])
        tv.cells[(ri, ci)] = it
    last = len(rows) - 1
    if norm(rows[last].text) in ("total", "totals", "overall"):
        tv.total_row = last
    return tv


# --------------------------------------------------------------------------- annotations / KPI
def annotation_number(it: TextItem) -> Optional[float]:
    """The total printed in a chart annotation such as 'Total: 1,250 units'."""
    return None if has_magnitude_suffix(it.text) else parse_num(it.text)


# --------------------------------------------------------------------------- status rule
@dataclass
class Rule:
    higher_is_worse: bool
    warn: float
    alert: float

    def state(self, v: float) -> Optional[str]:
        """'ok' | 'warn' | 'alert' from the printed value and rule; None when the value sits on a threshold."""
        if v == self.warn or v == self.alert:
            return None
        if self.higher_is_worse:
            return "alert" if v > self.alert else ("warn" if v > self.warn else "ok")
        return "alert" if v < self.alert else ("warn" if v < self.warn else "ok")


_RULE_OK = re.compile(r"OK\s*([<>])\s*(\d+(?:\.\d+)?)", re.I)
_RULE_ALERT = re.compile(r"ALERT\s*([<>])\s*(\d+(?:\.\d+)?)", re.I)
_RULE_WARN = re.compile(r"WARN\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", re.I)


def parse_rule(text: str) -> Optional[Rule]:
    """Parse 'green OK < 6% | amber WARN 6-9% | red ALERT > 9%' (and the reversed 'OK > 75% ... ALERT < 65%')."""
    ok, alert, warn = _RULE_OK.search(text), _RULE_ALERT.search(text), _RULE_WARN.search(text)
    if not (ok and alert and warn):
        return None
    a, b = float(warn.group(1)), float(warn.group(2))
    lo, hi = min(a, b), max(a, b)
    if ok.group(1) == "<" and alert.group(1) == ">":
        if float(ok.group(2)) != lo or float(alert.group(2)) != hi:
            return None
        return Rule(True, lo, hi)
    if ok.group(1) == ">" and alert.group(1) == "<":
        if float(ok.group(2)) != hi or float(alert.group(2)) != lo:
            return None
        return Rule(False, hi, lo)
    return None


def quoted_strings(question: str) -> list[str]:
    """Double-quoted substrings of a question (the titles / labels it names)."""
    return re.findall(r'"([^"]+)"', question)
