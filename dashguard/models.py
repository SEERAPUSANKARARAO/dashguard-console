"""DashGuard Bench: shared data contracts.

EVERY module imports its types from here. Field names are a contract between
independently developed modules. Do NOT rename or remove fields. If something
is missing, put it in the ``ext`` dict (widgets) or ``meta`` dict (tasks) and
report it to the integrator.

Conventions
-----------
* Pixel coordinates: origin top-left, (x0, y0, x1, y1), image pixels.
* A "clean" spec is internally consistent. A "faulty" spec is a clean spec
  mutated by exactly one fault (see ``dashguard.faults``).
* The renderer draws exactly what the spec says. It never "fixes" a fault.
  All faults live in the spec, never in the renderer.
* Ground truth is derived from the spec + FaultRecord by deterministic code,
  never from any model.
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"
CANVAS_W, CANVAS_H, CANVAS_DPI = 1600, 1000, 100

BBox = tuple[float, float, float, float]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #
class FaultType(str, Enum):
    NONE = "none"  # clean control
    VALUE_MISMATCH = "value_mismatch"
    LABEL_GEOMETRY_MISMATCH = "label_geometry_mismatch"
    BLANK_PANEL = "blank_panel"
    STATUS_THRESHOLD_MISMATCH = "status_threshold_mismatch"
    LEGEND_SWAP = "legend_swap"


FAULT_DEFINITIONS: dict[FaultType, str] = {
    FaultType.VALUE_MISMATCH: (
        "The same metric is printed in three places (e.g. KPI card, a table total, a chart "
        "annotation). Two agree and one shows a different number."
    ),
    FaultType.LABEL_GEOMETRY_MISMATCH: (
        "A printed value label on a bar does not match how tall the bar is actually drawn "
        "against the axis scale."
    ),
    FaultType.BLANK_PANEL: (
        "A panel that should contain a chart or table is empty, although other panels show "
        "that the data exists."
    ),
    FaultType.STATUS_THRESHOLD_MISMATCH: (
        "A status light colour contradicts the item's value and the threshold rule printed "
        "on the panel."
    ),
    FaultType.LEGEND_SWAP: (
        "The legend swatch colours are assigned to the wrong series: the legend disagrees "
        "with the coloured series names printed at the end of the lines."
    ),
}

# Which widget kinds can host which fault (used by scenario/faults/validators).
FAULT_WIDGET_KINDS: dict[FaultType, tuple[str, ...]] = {
    FaultType.VALUE_MISMATCH: ("kpi", "table", "bar", "line"),
    FaultType.LABEL_GEOMETRY_MISMATCH: ("bar",),
    FaultType.BLANK_PANEL: ("bar", "line", "table"),
    FaultType.STATUS_THRESHOLD_MISMATCH: ("status",),
    FaultType.LEGEND_SWAP: ("line",),
}

# Expected evidence modality of each fault family (verified empirically by the
# text-layer baseline; see docs/ARCHITECTURE.md section "Visual dependence").
FAULT_VISUAL_DEPENDENCE: dict[FaultType, str] = {
    FaultType.NONE: "mixed",
    FaultType.VALUE_MISMATCH: "text",
    FaultType.LABEL_GEOMETRY_MISMATCH: "visual",
    FaultType.BLANK_PANEL: "mixed",
    FaultType.STATUS_THRESHOLD_MISMATCH: "visual",
    FaultType.LEGEND_SWAP: "visual",
}

# Capability tags used for the per-capability strengths/weaknesses profile.
CAPABILITIES = [
    "text_reading",  # read printed numbers / labels
    "table_lookup",  # row/column association
    "bar_height_estimation",  # read a value from bar geometry
    "line_trend_reading",  # peak / trend / crossing from line geometry
    "legend_colour_mapping",  # colour <-> series mapping
    "status_colour_reading",  # status light colours
    "cross_widget_reconciliation",  # compare repeated information across panels
    "label_geometry_consistency",  # printed label vs drawn geometry
    "missing_content_detection",  # empty panel awareness
    "counting",
    "comparison",
]

Domain = Literal["manufacturing", "retail", "logistics"]
DOMAINS: tuple[str, ...] = ("manufacturing", "retail", "logistics")
ThemeName = Literal["light", "dark", "contrast", "warm"]
THEME_NAMES: tuple[str, ...] = ("light", "dark", "contrast", "warm")

AUDIT_QUESTION = (
    "This image is a business operations dashboard. Review it carefully and decide whether its "
    "content is internally consistent. A dashboard is faulty if it contains exactly one of "
    "these defects:\n"
    + "\n".join(f"- {ft.value}: {d}" for ft, d in FAULT_DEFINITIONS.items())
    + "\nIf no defect is present, the dashboard is consistent. Identify the faulty panel by its "
    "exact printed title and, if applicable, the specific element (bar category, series, table "
    "row or status item name)."
)


# --------------------------------------------------------------------------- #
# Spec: theme, canvas, widgets
# --------------------------------------------------------------------------- #
class Theme(StrictModel):
    name: ThemeName = "light"
    font_scale: float = 1.0  # 0.9 .. 1.2
    style_seed: int = 0  # palette slot permutation / minor jitter, never changes content


class Canvas(StrictModel):
    width: int = CANVAS_W
    height: int = CANVAS_H
    dpi: int = CANVAS_DPI


class GridPos(StrictModel):
    row: int
    col: int
    row_span: int = 1
    col_span: int = 1


class WidgetBase(StrictModel):
    id: str
    title: str  # printed on the panel; UNIQUE within a spec
    grid: GridPos
    blank: bool = False  # BLANK_PANEL fault: draw frame + title only
    ext: dict[str, Any] = Field(default_factory=dict)


class KpiCard(WidgetBase):
    kind: Literal["kpi"] = "kpi"
    metric_id: str
    value: float  # numeric value the card is meant to show
    unit: str = ""
    printed_text: str  # the big number as drawn, e.g. "1,250"
    caption: str = ""  # small text under the number
    delta_text: Optional[str] = None  # e.g. "+3.2% vs last week"


class BarChart(WidgetBase):
    kind: Literal["bar"] = "bar"
    categories: list[str]
    drawn_values: list[float]  # GEOMETRY: bar heights actually drawn
    printed_labels: list[str]  # text printed above bars ("" where none); len == len(categories)
    show_value_labels: bool = True
    label_decimals: int = 0
    y_label: str = ""
    unit: str = ""
    y_max: float  # axis top, y_min is 0
    y_ticks: list[float]
    horizontal: bool = False
    metric_id: Optional[str] = None
    annotation_text: Optional[str] = None  # e.g. "Total: 1,250 units"
    color_key: str = "s1"


class LineSeries(StrictModel):
    name: str
    color_key: str  # palette slot "s1".."s4"
    drawn_values: list[float]


class LegendEntry(StrictModel):
    name: str
    color_key: str  # swatch colour shown in the legend


class LineChart(WidgetBase):
    kind: Literal["line"] = "line"
    x_labels: list[str]
    series: list[LineSeries]
    legend: list[LegendEntry]  # clean: identical (name, color_key) pairs to ``series``
    end_labels: bool = True  # series names printed at the line end in the series colour
    y_label: str = ""
    unit: str = ""
    y_min: float = 0.0
    y_max: float
    y_ticks: list[float]
    annotation_text: Optional[str] = None
    metric_id: Optional[str] = None


class TableWidget(WidgetBase):
    kind: Literal["table"] = "table"
    columns: list[str]  # data columns (row-label column is implicit)
    row_labels: list[str]
    cells: list[list[str]]  # printed text, [row][col]
    cell_values: list[list[Optional[float]]]  # numeric truth per cell (None if text)
    total_row: bool = False  # last row is a total row


class StatusItem(StrictModel):
    name: str
    value: float
    unit: str = ""
    threshold_warn: float
    threshold_alert: float
    higher_is_worse: bool = True
    true_state: Literal["ok", "warn", "alert"]
    drawn_state: Literal["ok", "warn", "alert"]  # the light colour actually drawn


class StatusPanel(WidgetBase):
    kind: Literal["status"] = "status"
    items: list[StatusItem]
    rule_text: str  # e.g. "green OK < 3% | amber WARN 3-5% | red ALERT > 5%"


Widget = Annotated[
    Union[KpiCard, BarChart, LineChart, TableWidget, StatusPanel], Field(discriminator="kind")
]


class Metric(StrictModel):
    id: str
    name: str
    unit: str = ""
    value: float  # the true value


class Representation(StrictModel):
    widget_id: str
    slot: str  # "kpi.value" | "table.cell:{r}:{c}" | "chart.annotation"
    value: float  # numeric value the printed text currently represents
    text_template: str = "{v}"  # e.g. "Total: {v} units"
    decimals: int = 0


class RedundancyGroup(StrictModel):
    """One metric printed in several widgets. Generated specs have exactly 3 reps."""

    metric_id: str
    reps: list[Representation]


class DashboardSpec(StrictModel):
    schema_version: str = SCHEMA_VERSION
    spec_id: str
    seed: int
    domain: Domain
    title: str
    subtitle: str = ""
    theme: Theme = Field(default_factory=Theme)
    canvas: Canvas = Field(default_factory=Canvas)
    grid_rows: int
    grid_cols: int
    metrics: list[Metric]
    widgets: list[Widget]
    redundancy_groups: list[RedundancyGroup] = Field(default_factory=list)

    def widget(self, widget_id: str):
        for w in self.widgets:
            if w.id == widget_id:
                return w
        raise KeyError(widget_id)

    def widget_by_title(self, title: str):
        for w in self.widgets:
            if w.title == title:
                return w
        raise KeyError(title)

    def metric(self, metric_id: str) -> Metric:
        for m in self.metrics:
            if m.id == metric_id:
                return m
        raise KeyError(metric_id)

    def pixel_hash(self) -> str:
        """Hash of everything that affects pixels (excludes spec_id and ext)."""
        d = self.model_dump(mode="json")
        d.pop("spec_id", None)
        for w in d["widgets"]:
            w.pop("ext", None)
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# Spec helpers shared by scenario + faults (so both write identical text)
# --------------------------------------------------------------------------- #
def fmt_number(x: float, decimals: int = 0) -> str:
    """Deterministic number formatting with thousands separators."""
    return f"{x:,.{decimals}f}"


def rep_text(rep: Representation) -> str:
    return rep.text_template.format(v=fmt_number(rep.value, rep.decimals))


def apply_rep(spec: DashboardSpec, rep: Representation, value: float) -> None:
    """Write ``value`` into the widget slot named by ``rep`` and update rep.value (in place)."""
    rep.value = float(value)
    text = rep_text(rep)
    w = spec.widget(rep.widget_id)
    if rep.slot == "kpi.value":
        assert isinstance(w, KpiCard)
        w.printed_text = text
        w.value = float(value)
    elif rep.slot.startswith("table.cell:"):
        assert isinstance(w, TableWidget)
        _, r, c = rep.slot.split(":")
        w.cells[int(r)][int(c)] = text
        w.cell_values[int(r)][int(c)] = float(value)
    elif rep.slot == "chart.annotation":
        assert isinstance(w, (BarChart, LineChart))
        w.annotation_text = text
    else:
        raise ValueError(f"unknown slot {rep.slot!r}")


def derive_state(item: StatusItem) -> str:
    """Single source of truth for a status item's correct light colour."""
    if item.higher_is_worse:
        if item.value >= item.threshold_alert:
            return "alert"
        if item.value >= item.threshold_warn:
            return "warn"
        return "ok"
    if item.value <= item.threshold_alert:
        return "alert"
    if item.value <= item.threshold_warn:
        return "warn"
    return "ok"


# --------------------------------------------------------------------------- #
# Fault record + tasks
# --------------------------------------------------------------------------- #
class FaultRecord(StrictModel):
    fault_type: FaultType
    widget_id: Optional[str] = None  # primary affected widget (None when clean)
    widget_title: Optional[str] = None
    element: Optional[str] = None  # bar category / series / row label / status item name
    evidence_widget_ids: list[str] = Field(default_factory=list)  # widgets that prove the truth
    details: dict[str, Any] = Field(default_factory=dict)  # type-specific, see docs
    seed: int = 0
    magnitude: float = 0.0  # 0..1 visibility of the fault (bigger = easier)


class AnswerKind(str, Enum):
    BOOL = "bool"
    NUMBER = "number"
    COUNT = "count"
    CHOICE = "choice"
    TEXT = "text"
    AUDIT = "audit"


class AuditTruth(StrictModel):
    consistent: bool
    fault_type: FaultType
    faulty_widget: Optional[str] = None  # exact printed title
    faulty_element: Optional[str] = None
    widget_aliases: list[str] = Field(default_factory=list)  # also-accepted widget names


class AnswerSpec(StrictModel):
    kind: AnswerKind
    value: Any  # reference answer; for AUDIT: AuditTruth.model_dump(mode="json")
    tolerance_abs: Optional[float] = None
    tolerance_rel: Optional[float] = None
    options: Optional[list[str]] = None
    accepted: list[str] = Field(default_factory=list)  # extra accepted strings (TEXT/CHOICE)
    unit_hint: str = ""


class Task(StrictModel):
    task_id: str
    family: Literal["audit", "probe"]
    probe_type: Optional[str] = None
    capabilities: list[str] = Field(default_factory=list)  # subset of CAPABILITIES
    difficulty: int = 1  # 1..5
    question: str  # exactly what the evaluated model sees with the image
    answer: AnswerSpec  # HIDDEN reference answer
    spec_id: str
    image_path: str  # relative to dataset root, e.g. "images/<spec_id>.png"
    fault: Optional[FaultRecord] = None  # HIDDEN
    group_id: str  # base scenario id; tasks of one group are paired for sensitivity analysis
    variant: Literal["base", "clean_twin", "restyled"] = "base"
    visual_dependence: Literal["text", "visual", "mixed"] = "mixed"
    seed: int = 0
    meta: dict[str, Any] = Field(default_factory=dict)


class TaskDraft(StrictModel):
    """A task plus the exact spec to render for it (probes may use a label-hidden variant)."""

    task: Task
    spec: DashboardSpec


class BlindItem(StrictModel):
    """The ONLY view of a task an evaluated model (or text-layer baseline) may be given."""

    task_id: str
    image: str  # relative path
    question: str
    answer_kind: AnswerKind
    options: Optional[list[str]] = None


def to_blind_item(task: Task) -> BlindItem:
    """Single choke point for what is exposed to evaluated models. Never add truth fields."""
    return BlindItem(
        task_id=task.task_id,
        image=task.image_path,
        question=task.question,
        answer_kind=task.answer.kind,
        options=task.answer.options,
    )


# --------------------------------------------------------------------------- #
# Render metadata (for validators and the text-layer baseline)
# --------------------------------------------------------------------------- #
class TextItem(StrictModel):
    text: str
    widget_id: Optional[str] = None  # None for dashboard-level header text
    role: str  # title|kpi_value|kpi_caption|bar_label|tick|axis_title|legend|annotation|
    #            end_label|table_header|table_cell|table_row_label|status_name|status_value|rule|header
    bbox: BBox


class WidgetBox(StrictModel):
    widget_id: str
    bbox: BBox  # panel frame
    plot_bbox: Optional[BBox] = None  # inner plotting area (bar/line charts)


class AxisCalibration(StrictModel):
    """Pixel <-> value mapping of a chart's value axis (y for vertical, x for horizontal)."""

    widget_id: str
    px_at_min: float  # pixel coordinate of value ``v_min`` along the value axis
    px_at_max: float
    v_min: float
    v_max: float
    horizontal: bool = False


class BarBox(StrictModel):
    widget_id: str
    index: int
    category: str
    bbox: BBox  # the drawn bar rectangle
    drawn_value: float
    color_rgb: tuple[int, int, int]


class LinePointMeta(StrictModel):
    widget_id: str
    series: str
    index: int
    xy: tuple[float, float]
    drawn_value: float
    color_rgb: tuple[int, int, int]


class LightBox(StrictModel):
    widget_id: str
    item: str
    bbox: BBox
    drawn_state: str
    color_rgb: tuple[int, int, int]


class SwatchBox(StrictModel):
    widget_id: str
    name: str
    bbox: BBox
    color_rgb: tuple[int, int, int]


class RenderMeta(StrictModel):
    spec_id: str
    spec_pixel_hash: str
    image_sha256: str
    width: int
    height: int
    texts: list[TextItem] = Field(default_factory=list)
    widgets: list[WidgetBox] = Field(default_factory=list)
    axes: list[AxisCalibration] = Field(default_factory=list)
    bars: list[BarBox] = Field(default_factory=list)
    line_points: list[LinePointMeta] = Field(default_factory=list)
    lights: list[LightBox] = Field(default_factory=list)
    swatches: list[SwatchBox] = Field(default_factory=list)
    end_label_colors: list[SwatchBox] = Field(default_factory=list)  # text colour of end labels


# --------------------------------------------------------------------------- #
# Validation, responses, scores
# --------------------------------------------------------------------------- #
class CheckResult(StrictModel):
    name: str
    passed: bool
    severity: Literal["error", "warn"] = "error"
    detail: str = ""


class ValidationReport(StrictModel):
    task_id: str
    passed: bool  # True iff no error-severity check failed
    checks: list[CheckResult] = Field(default_factory=list)


class ModelResponse(StrictModel):
    task_id: str
    provider: str
    model_id: str
    condition: str = "image"  # image | question_only | text_layer | ...
    is_mock: bool = False
    prompt_version: str = ""
    prompt_sha256: str = ""
    temperature: float = 0.0
    max_tokens: int = 0
    image_sha256: str = ""
    raw_text: str = ""
    parsed: Optional[dict[str, Any]] = None
    parse_ok: bool = False
    latency_s: Optional[float] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    timestamp: str = ""
    error: Optional[str] = None


class TaskScore(StrictModel):
    task_id: str
    provider: str
    model_id: str
    condition: str = "image"
    is_mock: bool = False
    correct: bool
    score: float  # 0..1
    components: dict[str, Any] = Field(default_factory=dict)  # detection/classification/...
    error_category: Optional[str] = None


class BuildConfig(StrictModel):
    seed: int = 20261204
    n_per_fault: int = 12  # base scenarios per fault type
    n_clean: int = 12
    probes_per_group: int = 2
    domains: list[str] = Field(default_factory=lambda: list(DOMAINS))
    complexities: list[int] = Field(default_factory=lambda: [1, 2, 3])
    themes: list[str] = Field(default_factory=lambda: list(THEME_NAMES))
    restyle_fraction: float = 0.34  # share of faulty groups that also get a restyled twin
    fault_types: list[str] = Field(
        default_factory=lambda: [f.value for f in FaultType if f is not FaultType.NONE]
    )
    tier: Literal["standard", "hard"] = "standard"  # difficulty tier, see dashguard/tiers.py
