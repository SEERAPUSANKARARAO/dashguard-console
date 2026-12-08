"""status_threshold_mismatch: a status light colour contradicts value + printed threshold rule."""
from __future__ import annotations

import numpy as np

from dashguard.models import DashboardSpec, FaultRecord, FaultType, StatusPanel, derive_state
from dashguard.tiers import STANDARD

STATES = ("ok", "warn", "alert")


def _item_ok(item) -> bool:
    return item.true_state == derive_state(item) == item.drawn_state


HARD_MAGNITUDE_SCALE = 0.6  # borderline values make the contradiction harder to notice


def candidates(spec: DashboardSpec, tier: str = STANDARD) -> list[tuple[int, int]]:
    out = []
    for wi, w in enumerate(spec.widgets):
        if isinstance(w, StatusPanel) and not w.blank and w.rule_text:
            out.extend((wi, j) for j, it in enumerate(w.items) if _item_ok(it))
    return out


def pick_wrong_state(true_state: str, rng: np.random.Generator) -> str:
    """Different state; the two-step ok<->alert error is chosen half of the time."""
    if true_state == "warn":
        return "ok" if rng.random() < 0.5 else "alert"
    extreme = "alert" if true_state == "ok" else "ok"
    return extreme if rng.random() < 0.5 else "warn"


def inject(spec: DashboardSpec, rng: np.random.Generator, tier: str = STANDARD) -> FaultRecord:
    """The borderline values of the hard tier come from the scenario generator (every item of a hard
    dashboard sits next to its threshold); the injected fault itself is the same colour swap."""
    cands = candidates(spec, tier)
    wi, j = cands[int(rng.integers(len(cands)))]
    w = spec.widgets[wi]
    item = w.items[j]
    new_state = pick_wrong_state(item.true_state, rng)
    item.drawn_state = new_state
    steps = abs(STATES.index(new_state) - STATES.index(item.true_state))
    return FaultRecord(
        fault_type=FaultType.STATUS_THRESHOLD_MISMATCH,
        widget_id=w.id,
        widget_title=w.title,
        element=item.name,
        evidence_widget_ids=[w.id],  # printed value + rule text live in the same panel
        details={
            "item": item.name,
            "value": item.value,
            "thresholds": {
                "warn": item.threshold_warn,
                "alert": item.threshold_alert,
                "higher_is_worse": item.higher_is_worse,
            },
            "true_state": item.true_state,
            "drawn_state": new_state,
            "steps": steps,
            "rule_text": w.rule_text,
        },
        magnitude=(1.0 if steps == 2 else 0.6) * (1.0 if tier == STANDARD else HARD_MAGNITUDE_SCALE),
    )
