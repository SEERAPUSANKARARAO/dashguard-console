"""blank_panel: a chart/table panel is drawn empty although other panels prove the data exists."""
from __future__ import annotations

import numpy as np

from dashguard.models import BarChart, DashboardSpec, FaultRecord, FaultType, LineChart, TableWidget

from ._common import also_in, widgets_by_id

BLANKABLE = (BarChart, LineChart, TableWidget)


def evidence_for(spec: DashboardSpec, w) -> list[str]:
    """Evidence widget ids when ``w`` can be blanked, else []. All referenced widgets must exist,
    differ from ``w`` and be non-blank."""
    if not isinstance(w, BLANKABLE) or w.blank:
        return []
    ids = also_in(w)
    ws = widgets_by_id(spec)
    if not ids or any(i == w.id or i not in ws or ws[i].blank for i in ids):
        return []
    return list(dict.fromkeys(ids))


def candidates(spec: DashboardSpec, tier: str = "standard") -> list[int]:
    return [i for i, w in enumerate(spec.widgets) if evidence_for(spec, w)]


def metric_ids_of(spec: DashboardSpec, w) -> list[str]:
    """Metric hints (ext/attrs) plus any redundancy group that includes the widget."""
    out: list[str] = []
    hint = w.ext.get("metric_ids")
    if isinstance(hint, (list, tuple)):
        out.extend(str(x) for x in hint)
    for key in ("metric_id",):
        if isinstance(w.ext.get(key), str):
            out.append(w.ext[key])
    if getattr(w, "metric_id", None):
        out.append(w.metric_id)
    out.extend(g.metric_id for g in spec.redundancy_groups if any(r.widget_id == w.id for r in g.reps))
    return list(dict.fromkeys(out))


def inject(spec: DashboardSpec, rng: np.random.Generator, tier: str = "standard") -> FaultRecord:
    cands = candidates(spec)
    w = spec.widgets[cands[int(rng.integers(len(cands)))]]
    evidence = evidence_for(spec, w)
    w.blank = True
    return FaultRecord(
        fault_type=FaultType.BLANK_PANEL,
        widget_id=w.id,
        widget_title=w.title,
        element=None,
        evidence_widget_ids=evidence,
        details={"metric_ids": metric_ids_of(spec, w), "widget_kind": w.kind},
        magnitude=1.0,
    )
