"""value_mismatch: one of the three printed copies of a metric shows a different number."""
from __future__ import annotations

import numpy as np

from dashguard.models import (
    BarChart,
    DashboardSpec,
    FaultRecord,
    FaultType,
    KpiCard,
    LineChart,
    Representation,
    TableWidget,
    apply_rep,
    fmt_number,
    rep_text,
)

from dashguard.tiers import STANDARD, TIERS, FaultKnobs, get_tier

from ._common import clip01, to_float, widgets_by_id

MIN_REL_DIFF = TIERS[STANDARD].faults.value_min_rel_diff  # 0.08
MAGNITUDE_FULL = 0.30  # relative difference at which the fault counts as fully visible


def _slot_ok(spec: DashboardSpec, rep: Representation) -> bool:
    """The rep points at an existing, non-blank widget slot of the right kind."""
    ws = widgets_by_id(spec)
    w = ws.get(rep.widget_id)
    if w is None or w.blank:
        return False
    if rep.slot == "kpi.value":
        return isinstance(w, KpiCard)
    if rep.slot == "chart.annotation":
        return isinstance(w, (BarChart, LineChart))
    if rep.slot.startswith("table.cell:") and isinstance(w, TableWidget):
        parts = rep.slot.split(":")
        if len(parts) != 3 or not (parts[1].isdigit() and parts[2].isdigit()):
            return False
        r, c = int(parts[1]), int(parts[2])
        return 0 <= r < len(w.cells) and 0 <= c < len(w.cells[r]) and r < len(w.cell_values)
    return False


def _group_ok(spec: DashboardSpec, reps: list[Representation]) -> bool:
    """A clean 3-copy group: copies in distinct existing widgets, all slots valid, all values equal."""
    if len(reps) < 3 or len({r.widget_id for r in reps}) != len(reps):
        return False
    if not all(_slot_ok(spec, r) for r in reps):
        return False
    v0 = reps[0].value
    return all(abs(r.value - v0) <= 1e-9 * max(1.0, abs(v0)) for r in reps)


def candidates(spec: DashboardSpec, tier: str = STANDARD) -> list[tuple[int, int]]:
    """(group index, rep index) pairs that can be corrupted (the same for every tier)."""
    out: list[tuple[int, int]] = []
    for gi, g in enumerate(spec.redundancy_groups):
        if _group_ok(spec, g.reps):
            out.extend((gi, ri) for ri in range(len(g.reps)))
    return out


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def _int_digits(x: float) -> int:
    return len(str(int(abs(x))))


def corrupt_value(true_value: float, decimals: int, text_of, rng: np.random.Generator) -> float:
    """A plausible different value: >= 8% away (also from the printed true value), different text,
    same integer digit count when possible, and never a pure digit permutation of the true text.
    Always terminates with a valid value (deterministic fallback)."""
    true_text = text_of(true_value)
    printed_true = to_float(true_text)
    refs = [true_value] + ([printed_true] if printed_true is not None else [])

    def ok(new: float, strict_digits: bool) -> bool:
        if new < 0 <= true_value:
            return False
        text = text_of(new)
        if text == true_text or sorted(_digits(text)) == sorted(_digits(true_text)):
            return False
        if any(abs(r) > 0 and abs(new - r) < MIN_REL_DIFF * abs(r) for r in refs):
            return False
        return not strict_digits or _int_digits(new) == _int_digits(true_value)

    if true_value != 0:
        for attempt in range(60):
            rel = float(rng.uniform(0.10, 0.40))
            sign = 1.0 if rng.random() < 0.5 else -1.0
            new = round(true_value * (1.0 + sign * rel), decimals)
            if ok(new, strict_digits=attempt < 40):
                return new
    # deterministic fallback: walk outward until a valid value is found
    step = 10.0 ** (-decimals)
    base = abs(true_value)
    for factor in (1.12, 1.2, 1.3, 1.5, 2.0, 3.0, 5.0):
        for sign in (1.0, -1.0):
            new = round(true_value + sign * max(base * (factor - 1.0), step * factor), decimals)
            if ok(new, strict_digits=False):
                return new
    return round(true_value + 7 * step + base, decimals)  # pragma: no cover - unreachable in practice


def transpositions(value: float, decimals: int) -> list[float]:
    """Every value obtained by swapping two adjacent, different digits of the printed number
    (1,284 -> 1,248, 1,824, 2,184 ...). A swap that would put a zero in front is skipped."""
    text = fmt_number(value, decimals)
    pos = [i for i, ch in enumerate(text) if ch.isdigit()]
    out: list[float] = []
    for a, b in zip(pos, pos[1:]):
        if text[a] == text[b] or (a == pos[0] and text[b] == "0"):
            continue
        chars = list(text)
        chars[a], chars[b] = chars[b], chars[a]
        out.append(float("".join(chars).replace(",", "")))
    return out


def corrupt_value_subtle(true_value: float, decimals: int, text_of, rng: np.random.Generator,
                         knobs: FaultKnobs) -> tuple[float, str]:
    """Hard tier: a small, plausible corruption (``knobs.value_rel_diff``, 2-5% by default).

    With probability ``knobs.value_transposition_share`` the copy is an adjacent-digit transposition of
    the true number when one lands in the range (1,284 -> 1,248), otherwise the true value moved by a
    random relative amount. The difference is at least ``knobs.value_min_rel_diff`` (a transposition:
    ``value_transposition_rel``) of the true value and of its printed text, the text always differs. Returns ``(value, "transposition"|"offset")``."""
    lo, hi = knobs.value_rel_diff
    t_lo, t_hi = knobs.value_transposition_rel
    true_text = text_of(true_value)
    printed_true = to_float(true_text)
    refs = [r for r in [true_value, printed_true] if r is not None and abs(r) > 0]

    def rel(new: float) -> float:
        return abs(new - true_value) / abs(true_value) if true_value else float("inf")

    def ok(new: float, lo_: float = lo, hi_: float = hi) -> bool:
        if new < 0 <= true_value or text_of(new) == true_text:
            return False
        return all(abs(new - r) >= lo_ * abs(r) for r in refs) and lo_ <= rel(new) <= hi_

    if true_value != 0 and rng.random() < knobs.value_transposition_share:
        cands = [v for v in transpositions(true_value, decimals) if ok(v, t_lo, t_hi)]
        if cands:
            return cands[int(rng.integers(len(cands)))], "transposition"
    if true_value != 0:
        for _ in range(80):
            sign = 1.0 if rng.random() < 0.5 else -1.0
            new = round(true_value * (1.0 + sign * float(rng.uniform(lo, hi))), decimals)
            if ok(new):
                return new, "offset"
    step = 10.0 ** (-decimals)  # deterministic fallback (tiny or zero values)
    for k in range(1, 400):
        for sign in (1.0, -1.0):
            new = round(true_value + sign * k * step, decimals)
            if new >= 0 and text_of(new) != true_text and (true_value == 0 or lo * 0.99 <= rel(new) <= hi * 1.5):
                return new, "offset"
    return round(true_value + 7 * step + abs(true_value), decimals), "offset"  # pragma: no cover


def inject(spec: DashboardSpec, rng: np.random.Generator, tier: str = STANDARD) -> FaultRecord:
    """Mutates ``spec`` (already a private copy) in place and returns the record."""
    cands = candidates(spec, tier)
    gi, ri = cands[int(rng.integers(len(cands)))]
    group = spec.redundancy_groups[gi]
    rep = group.reps[ri]
    ws = widgets_by_id(spec)
    w = ws[rep.widget_id]
    true_value = rep.value
    true_text = rep_text(rep)
    text_of = lambda v: rep.text_template.format(v=fmt_number(v, rep.decimals))  # noqa: E731
    style = None
    if tier == STANDARD:
        new = corrupt_value(true_value, rep.decimals, text_of, rng)
    else:
        new, style = corrupt_value_subtle(true_value, rep.decimals, text_of, rng, get_tier(tier).faults)
    apply_rep(spec, rep, new)
    shown_text = rep_text(rep)
    agreeing = [r.widget_id for j, r in enumerate(group.reps) if j != ri]
    rel = abs(new - true_value) / abs(true_value) if true_value else 1.0
    element = None
    column = None
    if isinstance(w, TableWidget):
        _, r_s, c_s = rep.slot.split(":")
        r_i, c_i = int(r_s), int(c_s)
        element = w.row_labels[r_i] if r_i < len(w.row_labels) else None
        column = w.columns[c_i] if c_i < len(w.columns) else None
    return FaultRecord(
        fault_type=FaultType.VALUE_MISMATCH,
        widget_id=w.id,
        widget_title=w.title,
        element=element,
        evidence_widget_ids=agreeing,
        details={
            "metric_id": group.metric_id,
            "true_value": true_value,
            "shown_value": new,
            "agreeing_widget_ids": agreeing,
            "slot": rep.slot,
            "true_text": true_text,
            "shown_text": shown_text,
            "rel_diff": rel,
            "group_index": gi,
            "rep_index": ri,
            "column": column,
            **({"corruption": style} if style else {}),
        },
        magnitude=clip01(rel / MAGNITUDE_FULL),
    )
