"""Plain-English descriptions of tasks, reference answers and faults.

``describe_answer(task, spec=None)`` turns a task (or an ``AnswerSpec`` / ``AuditTruth`` /
``FaultRecord``) into one clear sentence a reviewer can check against the image, for example::

    Faulty panel: Orders split by store, bar Harbor Mall: printed 11,238 but drawn height about 14,600
    (a gap of 22% of the axis range).

Everything is derived from the hidden task data (fault record, answer, meta) and, when given, the
``DashboardSpec`` (to name evidence panels, units and colour words). Nothing here reads a model.
``describe_evidence`` says what in the image supports the answer; ``describe_question`` is a short
summary of what the model was asked.
"""
from __future__ import annotations

import math
from typing import Any, Optional, Union

from dashguard.models import (
    AnswerKind,
    AnswerSpec,
    AuditTruth,
    DashboardSpec,
    FaultRecord,
    FaultType,
    Task,
)

# Short names used in tables, legends and chart labels.
FAULT_LABELS: dict[str, str] = {
    "none": "Clean (no fault)",
    "value_mismatch": "Value mismatch",
    "label_geometry_mismatch": "Label vs bar height",
    "blank_panel": "Blank panel",
    "status_threshold_mismatch": "Status vs threshold",
    "legend_swap": "Legend swap",
}

# One-line plain-English definition of each fault family.
FAULT_PLAIN: dict[str, str] = {
    "none": "Nothing is wrong. The dashboard is internally consistent (a control, used to measure false alarms).",
    "value_mismatch": "The same metric is printed in three places; two agree and one shows a different number.",
    "label_geometry_mismatch": "A number printed on a bar does not match how tall the bar is actually drawn.",
    "blank_panel": "A panel that should hold a chart or table is empty although other panels show its data exists.",
    "status_threshold_mismatch": "A status light has a colour that contradicts its value and the rule printed on the panel.",
    "legend_swap": "Legend colours are assigned to the wrong series, so the legend disagrees with the line colours.",
}

# How each fault family relates to the visual evidence it needs (see FAULT_VISUAL_DEPENDENCE).
MODALITY_LABELS = {"text": "readable from printed text", "visual": "needs the picture", "mixed": "text and picture"}

PROBE_LABELS: dict[str, str] = {
    "read_kpi": "Read a KPI number",
    "table_lookup": "Look up a table cell",
    "table_argmax": "Highest/lowest table row",
    "table_count_above": "Count table rows above a threshold",
    "bar_read_value": "Estimate a bar value (no labels)",
    "bar_argmax": "Tallest/shortest bar (no labels)",
    "bar_compare": "Compare two bars (no labels)",
    "line_peak": "Peak/low of a line series",
    "line_value_at": "Estimate a line value",
    "line_series_colour": "Colour of a line series",
    "status_count": "Count status lights of a colour",
    "status_colour_of": "Colour of a named status light",
}

CAPABILITY_LABELS: dict[str, str] = {
    "text_reading": "Text reading",
    "table_lookup": "Table lookup",
    "bar_height_estimation": "Bar height estimation",
    "line_trend_reading": "Line trend reading",
    "legend_colour_mapping": "Legend colour mapping",
    "status_colour_reading": "Status colour reading",
    "cross_widget_reconciliation": "Cross-widget reconciliation",
    "label_geometry_consistency": "Label vs geometry",
    "missing_content_detection": "Missing-content detection",
    "counting": "Counting",
    "comparison": "Comparison",
}

ERROR_LABELS: dict[str, str] = {
    "false_alarm": "False alarm (clean flagged faulty)",
    "missed_fault": "Missed fault",
    "wrong_class": "Right panel area, wrong fault class",
    "wrong_widget": "Wrong panel named",
    "wrong_element": "Wrong element (answer still correct)",
    "wrong_value": "Wrong probe answer",
    "format_error": "Unusable answer format",
    "empty": "No answer (empty or API error)",
}

_STATE_WORDS = {"ok": "green", "warn": "amber", "alert": "red"}


def fault_label(ft: Any) -> str:
    key = ft.value if isinstance(ft, FaultType) else str(ft)
    return FAULT_LABELS.get(key, key.replace("_", " ").capitalize())


def probe_label(pt: Optional[str]) -> str:
    return PROBE_LABELS.get(pt or "", (pt or "").replace("_", " ").capitalize())


def capability_label(c: str) -> str:
    return CAPABILITY_LABELS.get(c, c.replace("_", " ").capitalize())


# --------------------------------------------------------------------------- #
# number helpers
# --------------------------------------------------------------------------- #
def fmt_num(x: Any, max_decimals: int = 2) -> str:
    """12345.6 -> '12,345.6'; integers without decimals; None -> '?'."""
    if x is None:
        return "?"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if math.isnan(v):
        return "?"
    s = f"{v:,.{max_decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def approx_num(x: Any, sig: int = 3) -> str:
    """Round to ``sig`` significant digits: 14583.05 -> '14,600'."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if v == 0 or math.isnan(v):
        return fmt_num(v)
    digits = sig - int(math.floor(math.log10(abs(v)))) - 1
    return fmt_num(round(v, digits), max_decimals=max(0, digits))


def _q(s: Any) -> str:
    return f"“{s}”"


def _titles(spec: Optional[DashboardSpec], ids: list[str]) -> list[str]:
    out: list[str] = []
    if spec is None:
        return out
    for i in ids:
        try:
            out.append(spec.widget(i).title)
        except KeyError:
            continue
    return out


def _join(items: list[str]) -> str:
    items = [_q(i) for i in items]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _state(s: Any) -> str:
    return _STATE_WORDS.get(str(s), str(s))


def _slot_phrase(slot: str) -> str:
    if slot == "kpi.value":
        return "KPI value"
    if slot.startswith("table.cell"):
        return "table cell"
    if slot == "chart.annotation":
        return "chart annotation"
    return "figure"


def _colour(theme: str, slot: Any) -> str:
    try:
        from dashguard.render.palette import color_name

        return color_name(theme, str(slot))
    except Exception:  # noqa: BLE001  render package optional for reporting
        return str(slot)


# --------------------------------------------------------------------------- #
# faults
# --------------------------------------------------------------------------- #
def describe_fault(fault: FaultRecord, spec: Optional[DashboardSpec] = None) -> str:
    """One sentence naming the faulty panel/element and what is wrong with it."""
    d = fault.details or {}
    ft = fault.fault_type
    title = fault.widget_title or "(unknown panel)"
    where = f"Faulty panel: {title}"
    if ft is FaultType.NONE:
        return "No fault: the dashboard is internally consistent."

    if ft is FaultType.VALUE_MISMATCH:
        ev = _titles(spec, list(fault.evidence_widget_ids))
        metric = d.get("metric_id", "the metric")
        if spec is not None:
            try:
                metric = spec.metric(d.get("metric_id")).name
            except KeyError:
                pass
        slot = _slot_phrase(str(d.get("slot", "")))
        shown = d.get("shown_text") or fmt_num(d.get("shown_value"))
        true = d.get("true_text") or fmt_num(d.get("true_value"))
        elem = ""
        if fault.element:
            elem = f", row {fault.element}" + (f", column {d['column']}" if d.get("column") else "")
        rel = d.get("rel_diff")
        out = f"{where}{elem} ({slot}): printed {_q(shown)} but the same metric ({metric}) reads {_q(true)}"
        if ev:
            out += f" in {_join(ev)}"
        if rel is not None:
            out += f" (a {rel:.0%} difference)"
        return out + "."

    if ft is FaultType.LABEL_GEOMETRY_MISMATCH:
        cat = fault.element or d.get("category", "?")
        gap = d.get("gap_frac_of_axis")
        out = (f"{where}, bar {cat}: printed {fmt_num(d.get('printed_value'))} but drawn height about "
               f"{approx_num(d.get('drawn_value'))}")
        if gap is not None:
            out += f" (a gap of {gap:.0%} of the axis range)"
        return out + "."

    if ft is FaultType.BLANK_PANEL:
        ev = _titles(spec, list(fault.evidence_widget_ids))
        kind = d.get("widget_kind", "panel")
        out = f"{where} ({kind}): the panel is empty (only its frame and title are drawn)"
        if ev:
            out += f", although {_join(ev)} still show the data it should display"
        return out + "."

    if ft is FaultType.STATUS_THRESHOLD_MISMATCH:
        item = fault.element or d.get("item", "?")
        unit = ""
        if spec is not None:
            try:
                w = spec.widget(fault.widget_id or "")
                unit = next((i.unit for i in getattr(w, "items", []) if i.name == item), "")
            except KeyError:
                pass
        rule = d.get("rule_text") or ""
        out = (f"{where}, item {item}: value {fmt_num(d.get('value'))}{(' ' + unit) if unit else ''}"
               f" is {_state(d.get('true_state'))} under the printed rule")
        if rule:
            out += f" ({rule})"
        return out + f", but its light is drawn {_state(d.get('drawn_state'))}."

    if ft is FaultType.LEGEND_SWAP:
        names = list(d.get("swapped_names") or [])
        series = d.get("series_colors") or {}
        legend = d.get("legend_colors") or {}
        theme = spec.theme.name if spec is not None else "light"
        if len(names) == 2:
            a, b = names
            return (f"{where}: the legend colours of {a} and {b} are swapped. The line for {a} is drawn "
                    f"{_colour(theme, series.get(a))} but the legend shows {a} as {_colour(theme, legend.get(a))}; "
                    f"the line for {b} is drawn {_colour(theme, series.get(b))} but the legend shows "
                    f"{_colour(theme, legend.get(b))}.")
        return f"{where}: the legend swatch colours disagree with the series colours."
    return f"{where}: {fault_label(ft)}."


def describe_truth(truth: AuditTruth, fault: Optional[FaultRecord] = None,
                   spec: Optional[DashboardSpec] = None) -> str:
    """Audit truth as a sentence. With the fault record the sentence is detailed."""
    if truth.consistent or truth.fault_type is FaultType.NONE:
        return ("No fault: the dashboard is internally consistent, so the correct audit answer is "
                "“consistent”.")
    if fault is not None and fault.fault_type is truth.fault_type:
        return describe_fault(fault, spec)
    out = f"Faulty panel: {truth.faulty_widget or '?'}"
    if truth.faulty_element:
        out += f", element {truth.faulty_element}"
    return out + f" ({fault_label(truth.fault_type)})."


# --------------------------------------------------------------------------- #
# probes
# --------------------------------------------------------------------------- #
def _unit(a: AnswerSpec, task: Optional[Task]) -> str:
    return f" {a.unit_hint}" if a.unit_hint else ""


def describe_probe(task: Task, spec: Optional[DashboardSpec] = None) -> str:
    a, m, pt = task.answer, task.meta or {}, task.probe_type or ""
    t = m.get("widget_title")
    v = a.value
    ext = m.get("extreme")
    try:
        if pt == "read_kpi" and t:
            return f"The KPI card {_q(t)} prints {fmt_num(v)}{_unit(a, task)}."
        if pt == "table_lookup" and t:
            return (f"In the table {_q(t)}, row {_q(m['row'])} under column {_q(m['column'])} shows "
                    f"{m.get('cell_text', fmt_num(v))}.")
        if pt == "table_argmax" and t:
            word = "lowest" if ext == "min" else "highest"
            return f"In the table {_q(t)}, the {word} value in column {_q(m['column'])} is in row {_q(v)}."
        if pt == "table_count_above" and t:
            return (f"{fmt_num(v)} row(s) of the table {_q(t)} have a value above {fmt_num(m['threshold'])} "
                    f"in column {_q(m['column'])}.")
        if pt == "bar_read_value" and t:
            tol = a.tolerance_abs
            return (f"In {_q(t)}, the bar for {_q(m['category'])} is about {fmt_num(v)}{_unit(a, task)}"
                    + (f" (accepted within ±{fmt_num(tol)})" if tol else "") + ". No labels are printed, so it is read from the axis.")
        if pt == "bar_argmax" and t:
            word = "shortest" if ext == "min" else "tallest"
            return f"In {_q(t)}, {_q(v)} has the {word} bar."
        if pt == "bar_compare" and t:
            rel = "taller" if bool(v) else "shorter"
            return (f"In {_q(t)}, the bar for {_q(m['a'])} is {rel} than the bar for {_q(m['b'])} "
                    f"(answer: {'true' if bool(v) else 'false'}).")
        if pt == "line_peak" and t:
            word = "lowest" if ext == "min" else "highest"
            return f"In {_q(t)}, the series {_q(m['series'])} reaches its {word} value at {_q(v)}."
        if pt == "line_value_at" and t:
            return (f"In {_q(t)}, the series {_q(m['series'])} is about {fmt_num(v)}{_unit(a, task)} at "
                    f"{_q(m['x_label'])}.")
        if pt == "line_series_colour" and t:
            return f"In {_q(t)}, the line of the series {_q(m['series'])} is {v}."
        if pt == "status_count" and t:
            return f"In {_q(t)}, {fmt_num(v)} status light(s) are {m.get('colour', '?')}."
        if pt == "status_colour_of" and t:
            return f"In {_q(t)}, the light next to {_q(m['item'])} is {v}."
    except KeyError:
        pass
    return f"Reference answer: {_describe_value(a)}."


def _describe_value(a: AnswerSpec) -> str:
    v = a.value
    if a.kind is AnswerKind.BOOL:
        return "true" if bool(v) else "false"
    if a.kind in (AnswerKind.NUMBER, AnswerKind.COUNT):
        tol = f" (within ±{fmt_num(a.tolerance_abs)})" if a.tolerance_abs else ""
        return f"{fmt_num(v)}{_unit(a, None)}{tol}"
    return str(v)


# --------------------------------------------------------------------------- #
# public entry points
# --------------------------------------------------------------------------- #
def describe_answer(task: Union[Task, AnswerSpec, AuditTruth, FaultRecord],
                    spec: Optional[DashboardSpec] = None) -> str:
    """The reference answer of ``task`` in one plain-English sentence (see module docstring)."""
    if isinstance(task, FaultRecord):
        return describe_fault(task, spec)
    if isinstance(task, AuditTruth):
        return describe_truth(task, None, spec)
    if isinstance(task, AnswerSpec):
        if task.kind is AnswerKind.AUDIT:
            return describe_truth(AuditTruth.model_validate(task.value), None, spec)
        return f"Reference answer: {_describe_value(task)}."
    if task.family == "audit" or task.answer.kind is AnswerKind.AUDIT:
        truth = AuditTruth.model_validate(task.answer.value)
        return describe_truth(truth, task.fault, spec)
    return describe_probe(task, spec)


def describe_evidence(task: Task, spec: Optional[DashboardSpec] = None) -> str:
    """What, visible in the image, supports the reference answer."""
    if task.family == "audit":
        truth = AuditTruth.model_validate(task.answer.value)
        if truth.consistent:
            return ("Every repeated figure agrees, every bar height matches its printed label, no panel is "
                    "empty, every status light matches its printed rule, and legend colours match the line colours.")
        f = task.fault
        ev = _titles(spec, list(f.evidence_widget_ids)) if f else []
        ft = truth.fault_type
        if ft is FaultType.VALUE_MISMATCH:
            return ("The other two printed copies of the metric"
                    + (f" (in {_join(ev)})" if ev else "") + " agree with each other and disagree with the corrupted one.")
        if ft is FaultType.LABEL_GEOMETRY_MISMATCH:
            return ("The bar's top edge can be read against the axis gridlines and does not sit where its printed "
                    "label says it should.")
        if ft is FaultType.BLANK_PANEL:
            return ("The panel frame and title are visible with nothing inside"
                    + (f", while {_join(ev)} still show the underlying data" if ev else "") + ".")
        if ft is FaultType.STATUS_THRESHOLD_MISMATCH:
            return ("The printed value, the threshold rule printed on the panel, and the colour of the light "
                    "can all be seen together; the colour contradicts the rule.")
        if ft is FaultType.LEGEND_SWAP:
            return ("Each series name is printed at the end of its line in the line's own colour; "
                    "the legend swatches disagree with those colours.")
        return "See the faulty panel."
    pt = task.probe_type or ""
    if pt in ("read_kpi", "table_lookup", "table_argmax", "table_count_above"):
        return "The answer is printed text in the named panel."
    if pt in ("bar_read_value", "bar_argmax", "bar_compare"):
        return "Value labels are hidden on this chart, so the answer is read from bar heights against the axis and gridlines."
    if pt in ("line_peak", "line_value_at"):
        return "The answer is read from the position of the named line against the axes."
    if pt == "line_series_colour":
        return "The series name is printed at the right end of its line in the line's colour."
    if pt in ("status_count", "status_colour_of"):
        return "The answer is read from the colour of the status lights in the named panel."
    return "The answer is visible in the named panel."


def describe_question(task: Task) -> str:
    """Short summary of what the model is asked (the exact text is in ``task.question``)."""
    if task.family == "audit":
        return ("Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty "
                "panel by its printed title and, where it applies, the element.")
    return task.question
