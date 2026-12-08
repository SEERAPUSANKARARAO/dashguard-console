"""Task construction: audit + probe tasks with deterministic reference answers.

    from dashguard.tasks import build_group
    drafts = build_group(group_seed=7, fault_type=FaultType.BLANK_PANEL, domain="retail",
                         complexity=2, theme="dark", n_probes=2, restyle=True)

Each ``TaskDraft`` carries the task and the exact ``DashboardSpec`` to render for it.
"""
from __future__ import annotations

from dashguard.faults import FaultNotApplicable

from .builder import build_group, nolabels_variant
from .probes import PROBE_TYPES, TEMPLATES, VISUAL_DEPENDENCE

__all__ = ["build_group", "nolabels_variant", "PROBE_TYPES", "TEMPLATES", "VISUAL_DEPENDENCE",
           "FaultNotApplicable"]
