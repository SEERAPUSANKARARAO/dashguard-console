"""Audit task construction: question, AuditTruth, capability tags and difficulty."""
from __future__ import annotations

import re
from typing import Optional

from dashguard.models import (
    FAULT_VISUAL_DEPENDENCE,
    AnswerKind,
    AnswerSpec,
    AuditTruth,
    DashboardSpec,
    FaultRecord,
    FaultType,
)

ALL_FAULT_CAPS = [
    "cross_widget_reconciliation",
    "label_geometry_consistency",
    "missing_content_detection",
    "status_colour_reading",
    "legend_colour_mapping",
]

AUDIT_CAPABILITIES: dict[FaultType, list[str]] = {
    FaultType.NONE: ALL_FAULT_CAPS,
    FaultType.VALUE_MISMATCH: ["cross_widget_reconciliation", "text_reading"],
    FaultType.LABEL_GEOMETRY_MISMATCH: ["label_geometry_consistency", "bar_height_estimation"],
    FaultType.BLANK_PANEL: ["missing_content_detection", "cross_widget_reconciliation"],
    FaultType.STATUS_THRESHOLD_MISMATCH: ["status_colour_reading", "text_reading"],
    FaultType.LEGEND_SWAP: ["legend_colour_mapping", "line_trend_reading"],
}

_BASE_DIFFICULTY = {
    FaultType.NONE: 3.0,
    FaultType.VALUE_MISMATCH: 2.0,
    FaultType.LABEL_GEOMETRY_MISMATCH: 3.0,
    FaultType.BLANK_PANEL: 1.5,
    FaultType.STATUS_THRESHOLD_MISMATCH: 3.0,
    FaultType.LEGEND_SWAP: 3.0,
}


def audit_difficulty(fault_type: FaultType, magnitude: float, complexity: int) -> int:
    """1..5: harder for subtle faults (low magnitude), denser dashboards and geometry-only faults."""
    x = _BASE_DIFFICULTY[fault_type] + 1.5 * (1.0 - magnitude) * (fault_type is not FaultType.NONE) \
        + 0.5 * (complexity - 1)
    return int(min(5, max(1, int(x + 0.5))))


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _alias_forms(title: str) -> list[str]:
    forms = [re.sub(r"\s*\([^)]*\)\s*$", "", title)]
    forms.append(re.split(r"\s+[-–—]\s+", title)[0])
    return [f.strip() for f in forms if f.strip() and _norm(f) != _norm(title)]


def title_aliases(spec: DashboardSpec, title: str) -> list[str]:
    """Also-accepted widget names: the title without a trailing "(unit)" or " - subtitle" part.
    An alias is dropped if it equals (or is the alias of) any other widget's title."""
    others = [_norm(t) for w in spec.widgets if w.title != title for t in [w.title] + _alias_forms(w.title)]
    out: list[str] = []
    for f in _alias_forms(title):
        if _norm(f) not in others and f not in out:
            out.append(f)
    return out


def audit_truth(spec: DashboardSpec, fault: Optional[FaultRecord]) -> AuditTruth:
    if fault is None or fault.fault_type is FaultType.NONE:
        return AuditTruth(consistent=True, fault_type=FaultType.NONE)
    return AuditTruth(
        consistent=False,
        fault_type=fault.fault_type,
        faulty_widget=fault.widget_title,
        faulty_element=fault.element,
        widget_aliases=title_aliases(spec, fault.widget_title or ""),
    )


def audit_answer(spec: DashboardSpec, fault: Optional[FaultRecord]) -> AnswerSpec:
    return AnswerSpec(kind=AnswerKind.AUDIT, value=audit_truth(spec, fault).model_dump(mode="json"))


def audit_visual_dependence(fault_type: FaultType) -> str:
    return FAULT_VISUAL_DEPENDENCE[fault_type]

