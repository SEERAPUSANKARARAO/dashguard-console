"""Shared helpers for the fault injectors."""
from __future__ import annotations

import re
from typing import Optional

import numpy as np

from dashguard.models import DashboardSpec, FaultType, WidgetBase

FAULT_ORDER = [f for f in FaultType]  # stable ordering used to salt the rng


class FaultNotApplicable(ValueError):
    """Raised by ``inject_fault`` when ``applicable()`` is False for the given spec and type."""


def make_rng(seed: int, fault_type: FaultType) -> np.random.Generator:
    """Generator derived from (seed, fault type). Never touches global state."""
    return np.random.default_rng([int(seed) % (1 << 62), 7001 + FAULT_ORDER.index(fault_type)])


def faulty_spec_id(spec: DashboardSpec, fault_type: FaultType) -> str:
    return f"{spec.spec_id}-{fault_type.value}"


def clone(spec: DashboardSpec) -> DashboardSpec:
    return spec.model_copy(deep=True)


def widgets_by_id(spec: DashboardSpec) -> dict[str, WidgetBase]:
    return {w.id: w for w in spec.widgets}


def also_in(w: WidgetBase) -> list[str]:
    """``ext["content_also_in"]`` as a clean list of strings (empty when absent or malformed)."""
    v = w.ext.get("content_also_in")
    if not isinstance(v, (list, tuple)):
        return []
    return [x for x in v if isinstance(x, str)]


_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def to_float(text: str) -> Optional[float]:
    """First number in a printed string, or None."""
    m = _NUM.search(text.replace("−", "-"))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:  # pragma: no cover - regex only yields parseable tokens
        return None


def axis_px(spec: DashboardSpec, horizontal: bool) -> float:
    """Assumed length in pixels of a chart's value axis (plot area ~55% of canvas height)."""
    return 0.55 * spec.canvas.height if not horizontal else 0.22 * spec.canvas.width


def clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))
