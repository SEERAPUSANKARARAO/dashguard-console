"""Fault injection: spec mutations with exact ``applicable()`` checks.

    from dashguard.faults import applicable, inject_fault
    faulty, record = inject_fault(clean_spec, FaultType.VALUE_MISMATCH, seed=3)

Faults are mutations of a deep copy of a clean ``DashboardSpec``; the renderer draws the mutated
spec verbatim, so the ground truth (``FaultRecord``) is known by construction.
"""
from __future__ import annotations

from dashguard.models import DashboardSpec, FaultRecord, FaultType
from dashguard.tiers import STANDARD, get_tier

from . import blank_panel, label_geometry, legend_swap, status, value_mismatch
from ._common import FaultNotApplicable, clone, faulty_spec_id, make_rng

_INJECTORS = {
    FaultType.VALUE_MISMATCH: value_mismatch,
    FaultType.LABEL_GEOMETRY_MISMATCH: label_geometry,
    FaultType.BLANK_PANEL: blank_panel,
    FaultType.STATUS_THRESHOLD_MISMATCH: status,
    FaultType.LEGEND_SWAP: legend_swap,
}

__all__ = ["applicable", "inject_fault", "FaultNotApplicable"]


def applicable(spec: DashboardSpec, fault_type: FaultType, tier: str = STANDARD) -> bool:
    """True iff ``inject_fault(spec, fault_type, seed, tier)`` succeeds for every seed.

    ``FaultType.NONE`` is always applicable (the spec is returned unchanged)."""
    fault_type = FaultType(fault_type)
    get_tier(tier)
    if fault_type is FaultType.NONE:
        return True
    return bool(_INJECTORS[fault_type].candidates(spec, tier))


def inject_fault(spec: DashboardSpec, fault_type: FaultType, seed: int,
                 tier: str = STANDARD) -> tuple[DashboardSpec, FaultRecord]:
    """Return ``(faulty_copy, record)``; the input is never mutated.

    New ``spec_id`` is ``f"{spec.spec_id}-{fault_type.value}"``. ``FaultType.NONE`` returns an
    identical copy (same ``spec_id``) and ``FaultRecord(fault_type=NONE)``.
    ``tier`` selects the fault knobs of ``dashguard/tiers.py`` (default: the standard tier).
    Raises ``FaultNotApplicable`` if the spec cannot host the fault."""
    fault_type = FaultType(fault_type)
    get_tier(tier)
    out = clone(spec)
    if fault_type is FaultType.NONE:
        return out, FaultRecord(fault_type=FaultType.NONE, seed=int(seed))
    mod = _INJECTORS[fault_type]
    if not mod.candidates(spec, tier):
        raise FaultNotApplicable(f"{fault_type.value} is not applicable to spec {spec.spec_id!r}")
    record = mod.inject(out, make_rng(seed, fault_type), tier)
    record.seed = int(seed)
    out.spec_id = faulty_spec_id(spec, fault_type)
    return out, record
