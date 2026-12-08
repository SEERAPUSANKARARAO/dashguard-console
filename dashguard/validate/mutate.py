"""Mutation testing of the validator: corrupt good tasks on purpose and check that ``validate_task`` rejects them.

This module is the *attacker*: it may read specs, metadata and fault records and may call the renderer
and fault injector to build realistic broken tasks. The validator it exercises (``checks``) does not.

Only MEANINGFUL mutants are counted: each mutator changes a task so that its reference answer is wrong,
the task is unanswerable / ambiguous, or the artifacts no longer match the declared ground truth. Mutators
return ``None`` when they do not apply to a task or would produce an equivalent mutant (same answer).
Pixel / hash level mutants come in two flavours: a plain one (the stored sha256 / pixel hash no longer
matches, the cheap integrity check catches it) and a ``_hashfixed`` one where the attacker also repairs the
hash, so only the independent re-derivation can notice.
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image

from dashguard.models import (
    AnswerKind, AuditTruth, BarChart, DashboardSpec, FaultRecord, FaultType, LineChart, RenderMeta, StatusPanel,
    TableWidget, Task, apply_rep, fmt_number,
)
from dashguard.render.palette import THEMES, hex_to_rgb
from dashguard.tiers import HARD, STANDARD, tier_of

from . import _img
from ._text import quoted_strings
from .checks import validate_task

Item = tuple[Task, DashboardSpec, RenderMeta, Path]
FAULTS = [f for f in FaultType if f is not FaultType.NONE]


@dataclass
class Mutant:
    name: str
    desc: str
    task: Task
    spec: DashboardSpec
    meta: RenderMeta
    path: Path
    fault: Optional[FaultRecord]


class Ctx:
    """Shared state of a suite run: rng, temp dir, lookup tables."""

    def __init__(self, items: list[Item], rng: np.random.Generator, tmp: Path):
        self.items, self.rng, self.tmp = items, rng, tmp
        self.n_img = 0
        self.by_spec = {it[1].spec_id: it for it in items}
        self.twins: dict[str, Item] = {}
        for it in items:
            if it[0].variant == "clean_twin":
                self.twins[it[0].group_id] = it

    def new_png(self, arr: np.ndarray) -> tuple[Path, str]:
        self.n_img += 1
        p = self.tmp / f"m{self.n_img}.png"
        Image.fromarray(np.ascontiguousarray(arr)).save(p, format="PNG")
        return p, hashlib.sha256(p.read_bytes()).hexdigest()

    def render(self, spec: DashboardSpec) -> tuple[Path, RenderMeta]:
        from dashguard.render import render_dashboard

        self.n_img += 1
        p = self.tmp / f"r{self.n_img}.png"
        return p, render_dashboard(spec, p)


# --------------------------------------------------------------------------- helpers
def _clone(it: Item) -> tuple[Task, DashboardSpec, RenderMeta, FaultRecord | None]:
    t, s, m, _ = it
    return t.model_copy(deep=True), s.model_copy(deep=True), m.model_copy(deep=True), (
        t.fault.model_copy(deep=True) if t.fault is not None else None)


def _mut(name: str, desc: str, it: Item, task=None, spec=None, meta=None, path=None, fault="same") -> Mutant:
    t, s, m, f = _clone(it)
    task = task or t
    if fault == "same":
        fault = task.fault
    task.fault = fault
    return Mutant(name, desc, task, spec or s, meta or m, path or it[3], fault)


def _other(rng, xs: list, not_: object):
    ys = [x for x in xs if x != not_]
    return ys[int(rng.integers(len(ys)))] if ys else None


def _is_audit(t: Task) -> bool:
    return t.family == "audit"


def _truth(t: Task) -> AuditTruth:
    return AuditTruth.model_validate(t.answer.value)


def _panel_bg(arr: np.ndarray, box) -> tuple[int, int, int]:
    return _img.mode_colour(_img.crop(arr, (box[0] + 6, box[1] + 6, box[2] - 6, box[3] - 6)))


def _widget_box(meta: RenderMeta, wid: str):
    return [w.bbox for w in meta.widgets if w.widget_id == wid][0]


def _bar_boxes(meta: RenderMeta, wid: str):
    return sorted([b for b in meta.bars if b.widget_id == wid], key=lambda b: b.index)


def _axis(meta: RenderMeta, wid: str):
    return [a for a in meta.axes if a.widget_id == wid][0]


def _set_bar_height(arr: np.ndarray, meta: RenderMeta, bar, new_h: float) -> np.ndarray:
    """Redraw one bar with a new pixel height (bg over the removed part / bar colour over the added part)."""
    a = np.array(arr)
    x0, y0, x1, y1 = (int(round(v)) for v in bar.bbox)
    ax = _axis(meta, bar.widget_id)
    span = abs(ax.px_at_min - ax.px_at_max)
    new_h = float(min(max(new_h, 6.0), span - 2))
    new_top = int(round(y1 - new_h))
    bg = _panel_bg(a, _widget_box(meta, bar.widget_id))
    if new_top > y0:
        a[y0:new_top, x0:x1] = bg
    elif new_top < y0:
        a[new_top:y0, x0:x1] = bar.color_rgb
    return a


def _recolour_box(arr: np.ndarray, box, src_rgb, to_rgb, tol: int = 40) -> np.ndarray:
    """Replace every pixel inside ``box`` (+1 px) that is close to ``src_rgb`` by ``to_rgb`` (shape is kept)."""
    a = np.array(arr)
    x0, y0, x1, y1 = _img.clip_box(a, box, 1)
    reg = a[y0:y1, x0:x1]
    m = _img.l1(reg, tuple(int(c) for c in src_rgb)) <= tol
    reg[m] = to_rgb
    a[y0:y1, x0:x1] = reg
    return a


def _recolour_text(arr: np.ndarray, box, to_rgb) -> np.ndarray:
    """Recolour anti-aliased text ink to another colour, preserving coverage."""
    a = np.array(arr)
    x0, y0, x1, y1 = _img.clip_box(a, box, 1)
    reg = a[y0:y1, x0:x1].astype(float)
    bg = np.array(_img.mode_colour(a[y0:y1, x0:x1]), dtype=float)
    ink, _bg, cov = _img.ink_colour(a, box)
    ink = np.array(ink, dtype=float)
    denom = max(float(np.abs(ink - bg).sum()), 1.0)
    alpha = np.clip(np.abs(reg - bg).sum(axis=-1) / denom, 0, 1)[..., None]
    out = bg + alpha * (np.array(to_rgb, dtype=float) - bg)
    a[y0:y1, x0:x1] = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    return a


def _status_rgb(theme: str, state: str):
    return hex_to_rgb(THEMES[theme]["status"][state])


def _series_rgb(theme: str, slot: str):
    return hex_to_rgb(THEMES[theme]["series"][slot])


# =========================================================================== answer-level mutators
def m_number_wrong(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    a = t.answer
    if a.kind is not AnswerKind.NUMBER or a.tolerance_abs is None:
        return None
    tol = max(float(a.tolerance_abs), 1e-9)
    delta = tol * float(c.rng.choice([2.5, 4.0])) * (1 if c.rng.random() < 0.5 else -1)
    new = float(a.value) + delta
    if new < 0 <= float(a.value):
        new = float(a.value) + abs(delta)
    t2 = t.model_copy(deep=True)
    t2.answer = a.model_copy(update={"value": round(new, 6)})
    return _mut("number_wrong_beyond_tolerance", f"{a.value} -> {t2.answer.value} (tol {tol:g})", it, task=t2)


def m_choice_wrong(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    a = t.answer
    if a.kind is not AnswerKind.CHOICE or not a.options:
        return None
    new = _other(c.rng, list(a.options), a.value)
    if new is None:
        return None
    t2 = t.model_copy(deep=True)
    t2.answer = a.model_copy(update={"value": new})
    return _mut("choice_wrong_option", f"{a.value!r} -> {new!r}", it, task=t2)


def m_count_wrong(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    a = t.answer
    if a.kind is not AnswerKind.COUNT:
        return None
    new = int(a.value) + (int(c.rng.choice([1, 2])) if (a.value == 0 or c.rng.random() < 0.5) else -1)
    t2 = t.model_copy(deep=True)
    t2.answer = a.model_copy(update={"value": new})
    return _mut("count_wrong", f"{a.value} -> {new}", it, task=t2)


def m_bool_flipped(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    if t.answer.kind is not AnswerKind.BOOL:
        return None
    t2 = t.model_copy(deep=True)
    t2.answer = t.answer.model_copy(update={"value": not t.answer.value})
    return _mut("bool_flipped", f"{t.answer.value} -> {not t.answer.value}", it, task=t2)


def _set_truth(task: Task, **kw) -> Task:
    t2 = task.model_copy(deep=True)
    tr = _truth(task).model_copy(update=kw)
    t2.answer = task.answer.model_copy(update={"value": tr.model_dump(mode="json")})
    return t2


def m_audit_wrong_widget(it: Item, c: Ctx) -> Optional[Mutant]:
    t, s = it[0], it[1]
    if not _is_audit(t) or _truth(t).consistent:
        return None
    new = _other(c.rng, [w.title for w in s.widgets], _truth(t).faulty_widget)
    return _mut("audit_wrong_faulty_widget", f"{_truth(t).faulty_widget!r} -> {new!r}", it,
                task=_set_truth(t, faulty_widget=new, widget_aliases=[]))


def m_audit_wrong_widget_rec(it: Item, c: Ctx) -> Optional[Mutant]:
    """Answer AND fault record both moved to another widget: only the artifacts can reveal it."""
    t, s = it[0], it[1]
    if not _is_audit(t) or _truth(t).consistent or t.fault is None:
        return None
    w2 = [w for w in s.widgets if w.title != _truth(t).faulty_widget]
    w = w2[int(c.rng.integers(len(w2)))]
    f2 = t.fault.model_copy(update={"widget_id": w.id, "widget_title": w.title})
    return _mut("audit_wrong_widget_record_consistent", f"{_truth(t).faulty_widget!r} -> {w.title!r} in answer and record",
                it, task=_set_truth(t, faulty_widget=w.title, widget_aliases=[]), fault=f2)


def _elements(spec: DashboardSpec, wid: str) -> list[str]:
    w = spec.widget(wid)
    if isinstance(w, BarChart):
        return list(w.categories)
    if isinstance(w, StatusPanel):
        return [i.name for i in w.items]
    if isinstance(w, LineChart):
        return [x.name for x in w.series]
    if isinstance(w, TableWidget):
        return list(w.row_labels)
    return []


def m_audit_wrong_element(it: Item, c: Ctx) -> Optional[Mutant]:
    t, s = it[0], it[1]
    if not _is_audit(t) or _truth(t).consistent or t.fault is None or _truth(t).faulty_element is None:
        return None
    pool = _elements(s, t.fault.widget_id)
    swapped = t.fault.details.get("swapped_names") or []
    new = _other(c.rng, [e for e in pool if e not in swapped], _truth(t).faulty_element)
    if new is None:
        return None
    return _mut("audit_wrong_faulty_element", f"{_truth(t).faulty_element!r} -> {new!r}", it,
                task=_set_truth(t, faulty_element=new))


def m_audit_wrong_type(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    if not _is_audit(t) or _truth(t).consistent:
        return None
    new = _other(c.rng, FAULTS, _truth(t).fault_type)
    return _mut("audit_wrong_fault_type", f"{_truth(t).fault_type.value} -> {new.value}", it,
                task=_set_truth(t, fault_type=new))


def m_audit_wrong_type_rec(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    if not _is_audit(t) or _truth(t).consistent or t.fault is None:
        return None
    new = _other(c.rng, FAULTS, _truth(t).fault_type)
    f2 = t.fault.model_copy(update={"fault_type": new})
    return _mut("audit_wrong_fault_type_record_consistent", f"{_truth(t).fault_type.value} -> {new.value} in answer and record",
                it, task=_set_truth(t, fault_type=new), fault=f2)


def m_flag_flipped(it: Item, c: Ctx) -> Optional[Mutant]:
    """Flip only ``consistent``: contradicts fault_type."""
    t = it[0]
    if not _is_audit(t):
        return None
    return _mut("audit_consistent_flag_flipped", f"consistent {_truth(t).consistent} -> {not _truth(t).consistent}", it,
                task=_set_truth(t, consistent=not _truth(t).consistent))


def m_faulty_as_clean(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    if not _is_audit(t) or _truth(t).consistent:
        return None
    t2 = _set_truth(t, consistent=True, fault_type=FaultType.NONE, faulty_widget=None, faulty_element=None,
                    widget_aliases=[])
    return _mut("audit_faulty_labelled_clean", "faulty dashboard answered 'consistent' (answer and fault record cleared)",
                it, task=t2, fault=None)


def m_clean_as_faulty(it: Item, c: Ctx) -> Optional[Mutant]:
    t, s = it[0], it[1]
    if not _is_audit(t) or not _truth(t).consistent:
        return None
    w = s.widgets[int(c.rng.integers(len(s.widgets)))]
    ft = FAULTS[int(c.rng.integers(len(FAULTS)))]
    f = FaultRecord(fault_type=ft, widget_id=w.id, widget_title=w.title, evidence_widget_ids=[w.id],
                    magnitude=0.8)
    t2 = _set_truth(t, consistent=False, fault_type=ft, faulty_widget=w.title)
    return _mut("audit_clean_labelled_faulty", f"clean dashboard answered {ft.value} on {w.title!r}", it, task=t2, fault=f)


def m_answer_swapped(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    pool = [o[0] for o in c.items if o[0].task_id != t.task_id and o[0].family == t.family
            and o[0].probe_type == t.probe_type and o[0].answer.kind is t.answer.kind
            and o[0].answer.value != t.answer.value]
    if not pool:
        return None
    o = pool[int(c.rng.integers(len(pool)))]
    t2 = t.model_copy(deep=True)
    t2.answer = o.answer.model_copy(deep=True)
    if t.answer.kind is AnswerKind.NUMBER and t.answer.tolerance_abs is not None and \
            abs(float(o.answer.value) - float(t.answer.value)) <= 2.0 * float(t.answer.tolerance_abs):
        return None  # would not be a wrong answer
    if t.answer.kind is AnswerKind.CHOICE and o.answer.value not in (t.answer.options or []):
        t2.answer = t.answer.model_copy(update={"value": o.answer.value})  # wrong value, original option list
    return _mut("answer_swapped_with_other_task", f"answer {t.answer.value!r} -> {t2.answer.value!r} (from {o.task_id})", it,
                task=t2)


def m_question_renamed(it: Item, c: Ctx) -> Optional[Mutant]:
    t = it[0]
    q = quoted_strings(t.question)
    if _is_audit(t) or not q:
        return None
    t2 = t.model_copy(deep=True)
    t2.question = t.question.replace(f'"{q[0]}"', f'"{q[0]} Overview"', 1)
    return _mut("question_title_renamed_nonexistent", f'"{q[0]}" -> "{q[0]} Overview"', it, task=t2)


def m_fault_record_changed(it: Item, c: Ctx) -> Optional[Mutant]:
    t, s = it[0], it[1]
    if t.fault is None or t.fault.widget_id is None:
        return None
    if c.rng.random() < 0.5:
        w2 = [w for w in s.widgets if w.id != t.fault.widget_id]
        w = w2[int(c.rng.integers(len(w2)))]
        f2 = t.fault.model_copy(update={"widget_id": w.id, "widget_title": w.title})
        d = f"fault widget {t.fault.widget_title!r} -> {w.title!r}"
    else:
        ft = _other(c.rng, FAULTS, t.fault.fault_type)
        f2 = t.fault.model_copy(update={"fault_type": ft})
        d = f"fault type {t.fault.fault_type.value} -> {ft.value}"
    return _mut("fault_record_changed", d, it, fault=f2)


# =========================================================================== image / meta level
def _swap_image(it: Item, c: Ctx, fix: bool) -> Optional[Mutant]:
    t = it[0]
    pool = [o for o in c.items if o[1].spec_id != it[1].spec_id]
    if not pool:
        return None
    o = pool[int(c.rng.integers(len(pool)))]
    m2 = it[2].model_copy(deep=True)
    if fix:
        m2.image_sha256 = hashlib.sha256(Path(o[3]).read_bytes()).hexdigest()
    return _mut("image_swapped_other_spec" + ("_hashfixed" if fix else ""), f"image of {o[1].spec_id} for {it[1].spec_id}",
                it, meta=m2, path=o[3])


def m_image_swapped(it: Item, c: Ctx) -> Optional[Mutant]:
    return _swap_image(it, c, False)


def m_image_swapped_fixed(it: Item, c: Ctx) -> Optional[Mutant]:
    return _swap_image(it, c, True)


def _twin_swap(it: Item, c: Ctx) -> Optional[Mutant]:
    """Faulty task whose spec, metadata and image are those of the clean twin (fault missing from the image)."""
    t = it[0]
    tw = c.twins.get(t.group_id)
    if tw is None or not _is_audit(t) or _truth(t).consistent or t.variant != "base":
        return None
    return Mutant("fault_removed_from_image", f"{t.group_id}: faulty answer on the clean twin's artifacts",
                  t.model_copy(deep=True), tw[1].model_copy(deep=True), tw[2].model_copy(deep=True), tw[3],
                  t.fault.model_copy(deep=True) if t.fault else None)


# ---- pixel edits keyed on what the task depends on
def _pixel_edit(it: Item, c: Ctx) -> Optional[tuple[np.ndarray, str]]:
    """(new pixel array, description) that makes the task's reference answer wrong, or None."""
    t, s, m, path = it
    arr = np.array(_img.load_rgb(path))
    rng = c.rng
    pt = t.probe_type
    if _is_audit(t):
        tr = _truth(t)
        ft = tr.fault_type
        if ft is FaultType.LABEL_GEOMETRY_MISMATCH and t.fault is not None:
            bars = _bar_boxes(m, t.fault.widget_id)
            i = int(t.fault.details["index"])
            ax = _axis(m, t.fault.widget_id)
            ppu = abs(ax.px_at_min - ax.px_at_max) / ax.v_max
            target = float(t.fault.details["printed_value"])  # make the bar match its label: fault gone
            return _set_bar_height(arr, m, bars[i], target * ppu), "faulty bar redrawn to match its label"
        if ft is FaultType.STATUS_THRESHOLD_MISMATCH and t.fault is not None:
            lb = [x for x in m.lights if x.widget_id == t.fault.widget_id and x.item == t.fault.details["item"]][0]
            return _recolour_box(arr, lb.bbox, lb.color_rgb, _status_rgb(s.theme.name, t.fault.details["true_state"])), \
                "faulty light recoloured to the correct state"
        if ft is FaultType.LEGEND_SWAP and t.fault is not None:
            sw = [x for x in m.swatches if x.widget_id == t.fault.widget_id and x.name in t.fault.details["swapped_names"]]
            if len(sw) == 2:
                a = _recolour_box(arr, sw[0].bbox, sw[0].color_rgb, sw[1].color_rgb)
                return _recolour_box(a, sw[1].bbox, sw[1].color_rgb, sw[0].color_rgb), "legend swatches swapped back"
        if ft is FaultType.BLANK_PANEL and t.fault is not None:
            box = _widget_box(m, t.fault.widget_id)
            a = np.array(arr)
            x0, y0, x1, y1 = (int(v) for v in box)
            a[y0 + 70:y1 - 20, x0 + 20:x1 - 20:3] = (90, 90, 160)  # junk marks in the empty panel
            return a, "marks painted into the blank panel"
        if tr.consistent:
            bars = [b for b in m.bars]
            if bars:
                b = bars[int(rng.integers(len(bars)))]
                ax = _axis(m, b.widget_id)
                span = abs(ax.px_at_min - ax.px_at_max)
                cur = b.bbox[3] - b.bbox[1]
                new = cur - 0.3 * span if cur > 0.4 * span else cur + 0.3 * span
                if not any(x.widget_id == b.widget_id and x.drawn_value != 0 for x in m.bars):
                    return None
                if any(tx.role == "bar_label" and tx.widget_id == b.widget_id for tx in m.texts):
                    return _set_bar_height(arr, m, b, new), f"bar {b.category!r} height changed on a clean dashboard"
            if m.lights:
                lb = m.lights[int(rng.integers(len(m.lights)))]
                other = _other(rng, ["ok", "warn", "alert"], lb.drawn_state)
                return _recolour_box(arr, lb.bbox, lb.color_rgb, _status_rgb(s.theme.name, other)), \
                    f"light {lb.item!r} recoloured {lb.drawn_state}->{other} on a clean dashboard"
        return None
    # probes
    wid = t.meta.get("widget_id")
    if pt in ("bar_read_value", "bar_argmax", "bar_compare") and wid:
        bars = _bar_boxes(m, wid)
        ax = _axis(m, wid)
        span = abs(ax.px_at_min - ax.px_at_max)
        h = {b.category: b.bbox[3] - b.bbox[1] for b in bars}
        byc = {b.category: b for b in bars}
        if pt == "bar_read_value":
            b = byc[t.meta["category"]]
            cur = h[b.category]
            new = cur - 0.18 * span if cur > 0.4 * span else cur + 0.18 * span
            return _set_bar_height(arr, m, b, new), f"bar {b.category!r} height shifted by 18% of the axis"
        if pt == "bar_argmax":
            winner = byc[t.answer.value]
            others = sorted((v for k, v in h.items() if k != winner.category), reverse=(t.meta.get("extreme") != "min"))
            second = others[0]
            new = second - 0.12 * span if t.meta.get("extreme") != "min" else second + 0.12 * span
            return _set_bar_height(arr, m, winner, new), f"winning bar {winner.category!r} moved past the runner-up"
        if pt == "bar_compare":
            a, b = byc[t.meta["a"]], byc[t.meta["b"]]
            new = h[b.category] - 0.12 * span if t.answer.value is True else h[b.category] + 0.12 * span
            return _set_bar_height(arr, m, a, new), f"bar {a.category!r} moved to the other side of {b.category!r}"
    if pt in ("status_colour_of", "status_count") and wid:
        lights = [x for x in m.lights if x.widget_id == wid]
        if pt == "status_colour_of":
            lb = [x for x in lights if x.item == t.meta["item"]][0]
            other = _other(rng, ["ok", "warn", "alert"], lb.drawn_state)
            return _recolour_box(arr, lb.bbox, lb.color_rgb, _status_rgb(s.theme.name, other)), \
                f"light {lb.item!r} recoloured {lb.drawn_state}->{other}"
        state = t.meta["state"]
        hit = [x for x in lights if x.drawn_state == state]
        if hit:
            lb = hit[0]
            other = _other(rng, ["ok", "warn", "alert"], state)
            return _recolour_box(arr, lb.bbox, lb.color_rgb, _status_rgb(s.theme.name, other)), "one counted light recoloured"
    if pt == "line_series_colour" and wid:
        ec = [x for x in m.end_label_colors if x.widget_id == wid and x.name == t.meta["series"]][0]
        slots = ["s1", "s2", "s3", "s4"]
        cur = t.meta["color_key"]
        new = _other(rng, slots, cur)
        return _recolour_text(arr, ec.bbox, _series_rgb(s.theme.name, new)), f"end label of {ec.name!r} recoloured {cur}->{new}"
    if pt in ("read_kpi", "table_lookup", "table_argmax", "table_count_above", "bar_read_value") and wid:
        it_ = [x for x in m.texts if x.widget_id == wid and x.role in ("kpi_value", "table_cell")]
        if it_:
            x = it_[int(rng.integers(len(it_)))]
            a = np.array(arr)
            x0, y0, x1, y1 = _img.clip_box(a, x.bbox, 1)
            a[y0:y1, x0:x1] = _img.mode_colour(a[y0:y1, x0:x1])
            return a, f"printed text {x.text!r} erased from the image (text layer still lists it)"
    return None


def _pixel_mutant(it: Item, c: Ctx, fix: bool) -> Optional[Mutant]:
    r = _pixel_edit(it, c)
    if r is None:
        return None
    arr, desc = r
    p, sha = c.new_png(arr)
    m2 = it[2].model_copy(deep=True)
    if fix:
        m2.image_sha256 = sha
    return _mut("pixel_tamper" + ("_hashfixed" if fix else ""), desc, it, meta=m2, path=p)


def m_pixel_tamper(it: Item, c: Ctx) -> Optional[Mutant]:
    return _pixel_mutant(it, c, False)


def m_pixel_tamper_fixed(it: Item, c: Ctx) -> Optional[Mutant]:
    return _pixel_mutant(it, c, True)


def _tamper_table_probe(it: Item, c: Ctx) -> Optional[Mutant]:
    """Change the printed cell that decides a table_argmax / table_count_above answer."""
    t, s, m, _ = it
    w = s.widget(t.meta["widget_id"])
    col = w.columns.index(t.meta["column"])
    rows = [r for r in range(len(w.row_labels)) if not (w.total_row and r == len(w.row_labels) - 1)]
    vals = {r: (w.cell_values[r][col] or 0.0) for r in rows}
    if t.probe_type == "table_argmax":
        winner = w.row_labels.index(t.answer.value)
        new_text = "0" if t.meta.get("extreme") != "min" else "9,999,999"
        target_cell = w.cells[winner][col]
    else:
        thr = float(t.meta["threshold"])
        above = [r for r in rows if vals[r] > thr]
        pick = above[0] if above else rows[0]
        new_text = "0" if above else "9,999,999"
        target_cell = w.cells[pick][col]
    idx = [i for i, x in enumerate(m.texts) if x.widget_id == w.id and x.role == "table_cell" and x.text == target_cell]
    if not idx:
        return None
    m2 = m.model_copy(deep=True)
    m2.texts[idx[0]] = m2.texts[idx[0]].model_copy(update={"text": new_text})
    return _mut("meta_text_tampered", f"decisive table cell {target_cell!r} -> {new_text!r} in the text layer", it, meta=m2)


def m_meta_text_tampered(it: Item, c: Ctx) -> Optional[Mutant]:
    """Change the printed string (in the text layer) of the element the answer depends on."""
    t, s, m, _ = it
    texts = m.texts
    cand: list[int] = []
    if _is_audit(t):
        tr = _truth(t)
        if tr.fault_type is FaultType.VALUE_MISMATCH and t.fault is not None:
            cand = [i for i, x in enumerate(texts) if x.widget_id == t.fault.widget_id
                    and x.text == t.fault.details.get("shown_text")]
        elif tr.fault_type is FaultType.STATUS_THRESHOLD_MISMATCH and t.fault is not None:
            cand = [i for i, x in enumerate(texts) if x.widget_id == t.fault.widget_id and x.role == "rule"]
        elif tr.fault_type is FaultType.LABEL_GEOMETRY_MISMATCH and t.fault is not None:
            cand = [i for i, x in enumerate(texts) if x.widget_id == t.fault.widget_id and x.role == "bar_label"
                    and x.text == fmt_number(t.fault.details["printed_value"], 0)]
        elif tr.fault_type is FaultType.LEGEND_SWAP and t.fault is not None:
            cand = [i for i, x in enumerate(texts) if x.widget_id == t.fault.widget_id and x.role == "legend"
                    and x.text == t.fault.element]
        elif tr.fault_type is FaultType.BLANK_PANEL and t.fault is not None:
            cand = [i for i, x in enumerate(texts) if x.widget_id == t.fault.widget_id and x.role == "title"]
    else:
        wid = t.meta.get("widget_id")
        pt = t.probe_type
        if pt == "read_kpi":
            cand = [i for i, x in enumerate(texts) if x.widget_id == wid and x.role == "kpi_value"]
        elif pt == "table_lookup":
            cand = [i for i, x in enumerate(texts) if x.widget_id == wid and x.role == "table_cell"
                    and x.text == t.meta.get("cell_text")]
        elif pt in ("table_argmax", "table_count_above"):
            return _tamper_table_probe(it, c)
        elif pt in ("bar_read_value", "bar_argmax", "bar_compare", "line_peak", "line_value_at"):
            target = {"bar_read_value": t.meta.get("category"), "bar_argmax": t.answer.value, "bar_compare": t.meta.get("a"),
                      "line_peak": t.answer.value, "line_value_at": t.meta.get("x_label")}[pt]
            cand = [i for i, x in enumerate(texts) if x.widget_id == wid and x.role == "tick" and x.text == target]
        elif pt in ("line_series_colour", "status_colour_of", "status_count"):
            cand = [i for i, x in enumerate(texts) if x.widget_id == wid and x.role in ("end_label", "status_name")]
    if not cand:
        return None
    i = cand[int(c.rng.integers(len(cand)))]
    old = texts[i].text
    if texts[i].role in ("title", "legend", "end_label", "status_name", "tick") and not old.replace(",", "").replace(".", "").isdigit():
        new = old + " X"
    elif texts[i].role == "rule":
        new = old.replace("<", "#").replace(">", "<").replace("#", ">")
    else:
        digits = [ch for ch in old if ch.isdigit()]
        if not digits:
            return None
        new = old.replace(digits[0], str((int(digits[0]) + 3) % 10), 1)
    if new == old:
        return None
    m2 = m.model_copy(deep=True)
    m2.texts[i] = m2.texts[i].model_copy(update={"text": new})
    return _mut("meta_text_tampered", f"text layer {old!r} -> {new!r} ({texts[i].role})", it, meta=m2)


# ---- spec edited after rendering
def _spec_tamper(it: Item, c: Ctx, fix: bool) -> Optional[Mutant]:
    t, s, m, _ = it
    s2 = s.model_copy(deep=True)
    desc = None
    if _is_audit(t) and t.fault is not None and t.fault.fault_type is FaultType.LEGEND_SWAP:
        w = s2.widget(t.fault.widget_id)
        ent = [e for e in w.legend if e.name in t.fault.details["swapped_names"]]
        ent[0].color_key, ent[1].color_key = ent[1].color_key, ent[0].color_key
        desc = "legend swapped back in the spec"
    elif _is_audit(t) and t.fault is not None and t.fault.fault_type is FaultType.STATUS_THRESHOLD_MISMATCH:
        w = s2.widget(t.fault.widget_id)
        item = [i for i in w.items if i.name == t.fault.details["item"]][0]
        item.drawn_state = item.true_state
        desc = "light state reset to the true state in the spec"
    else:
        bars = [w for w in s2.widgets if isinstance(w, BarChart) and not w.blank]
        if not bars:
            return None
        w = bars[int(c.rng.integers(len(bars)))]
        i = int(c.rng.integers(len(w.drawn_values)))
        old = w.drawn_values[i]
        new = round(min(w.y_max * 0.97, old * 1.6 + 0.1 * w.y_max), 2)
        if abs(new - old) < 0.08 * w.y_max:  # bar already near the cap: the edit would be sub-pixel (equivalent mutant)
            new = round(max(0.03 * w.y_max, old * 0.4), 2)
        w.drawn_values[i] = new
        desc = f"drawn value of bar {w.categories[i]!r} changed in the spec"
    m2 = m.model_copy(deep=True)
    if fix:
        m2.spec_pixel_hash = s2.pixel_hash()
    return _mut("spec_tamper_after_render" + ("_hashfixed" if fix else ""), desc, it, spec=s2, meta=m2)


def m_spec_tamper(it: Item, c: Ctx) -> Optional[Mutant]:
    return _spec_tamper(it, c, False)


def m_spec_tamper_fixed(it: Item, c: Ctx) -> Optional[Mutant]:
    return _spec_tamper(it, c, True)


# =========================================================================== re-rendered mutants
def _render_mutant(name: str, desc: str, it: Item, c: Ctx, spec: DashboardSpec, fault="same") -> Mutant:
    p, meta = c.render(spec)
    return _mut(name, desc, it, spec=spec, meta=meta, path=p, fault=fault)


def _spec_copy(it: Item) -> DashboardSpec:
    return it[1].model_copy(deep=True)


def m_subtle_fault(it: Item, c: Ctx) -> Optional[Mutant]:
    """Re-render a faulty task with the fault made too subtle to see (record updated to match the spec)."""
    t, s = it[0], _spec_copy(it)
    f = t.fault
    if not _is_audit(t) or f is None:
        return None
    d = dict(f.details)
    hard = tier_of(t.meta) == HARD
    gap = 0.05 if hard else 0.07  # share of the axis, below the tier's visibility floor (hard: 9%, standard: 12%)
    rel = 1.01 if hard else 1.03  # below the tier's floor (hard: 1.5%, standard: 8%)
    if f.fault_type is FaultType.LABEL_GEOMETRY_MISMATCH:
        w = s.widget(f.widget_id)
        i = int(d["index"])
        label = float(d["printed_value"])
        sign = 1.0 if d["drawn_value"] >= label else -1.0
        new = label + sign * gap * w.y_max
        if not 0.05 * w.y_max <= new <= 0.98 * w.y_max:
            new = label - sign * gap * w.y_max
        if d["changed"] == "label":  # keep the geometry fixed, move the label closer
            w.printed_labels[i] = fmt_number(float(d["drawn_value"]) + gap * w.y_max * (1 if label > d["drawn_value"] else -1),
                                             w.label_decimals)
            d["printed_value"] = float(w.printed_labels[i].replace(",", ""))
        else:
            w.drawn_values[i] = round(new, 2)
            d["drawn_value"] = round(new, 2)
        d["gap_frac_of_axis"] = gap
        f2 = f.model_copy(update={"details": d, "magnitude": 2 * gap})
        return _render_mutant("fault_magnitude_below_threshold", f"label/bar gap shrunk to {gap:.0%} of the axis", it, c, s, fault=f2)
    if f.fault_type is FaultType.VALUE_MISMATCH:
        g = s.redundancy_groups[int(d["group_index"])]
        rep = g.reps[int(d["rep_index"])]
        true = float(d["true_value"])
        new = float(round(true * rel)) if rep.decimals == 0 else round(true * rel, rep.decimals)
        if abs(new - true) < 1e-9:
            return None
        apply_rep(s, rep, new)
        d["shown_value"], d["rel_diff"] = new, abs(new - true) / true
        f2 = f.model_copy(update={"details": d, "magnitude": 0.1})
        return _render_mutant("fault_magnitude_below_threshold", f"printed copies differ by {rel - 1:.0%} only", it, c, s, fault=f2)
    return None


def m_tie(it: Item, c: Ctx) -> Optional[Mutant]:
    """Make the probe ambiguous: the runner-up becomes equal to the winner (re-rendered)."""
    t, s = it[0], _spec_copy(it)
    pt, wid = t.probe_type, t.meta.get("widget_id")
    if _is_audit(t) or not wid:
        return None
    w = s.widget(wid)
    if pt == "bar_argmax" and isinstance(w, BarChart):
        ext = t.meta.get("extreme", "max")
        order = sorted(range(len(w.drawn_values)), key=lambda i: w.drawn_values[i], reverse=(ext != "min"))
        w.drawn_values[order[1]] = w.drawn_values[order[0]]
        return _render_mutant("duplicate_tied_probe", "runner-up bar made equal to the winner", it, c, s)
    if pt == "bar_compare" and isinstance(w, BarChart):
        ia, ib = w.categories.index(t.meta["a"]), w.categories.index(t.meta["b"])
        w.drawn_values[ia] = w.drawn_values[ib]
        return _render_mutant("duplicate_tied_probe", "the two compared bars made equal", it, c, s)
    if pt == "table_argmax" and isinstance(w, TableWidget):
        col = w.columns.index(t.meta["column"])
        rows = [r for r in range(len(w.row_labels)) if not (w.total_row and r == len(w.row_labels) - 1)]
        ext = t.meta.get("extreme", "max")
        rows.sort(key=lambda r: w.cell_values[r][col] or 0.0, reverse=(ext != "min"))
        w.cells[rows[1]][col] = w.cells[rows[0]][col]
        w.cell_values[rows[1]][col] = w.cell_values[rows[0]][col]
        return _render_mutant("duplicate_tied_probe", "runner-up table value made equal to the winner", it, c, s)
    if pt == "line_peak" and isinstance(w, LineChart):
        ser = [x for x in w.series if x.name == t.meta["series"]][0]
        ext = t.meta.get("extreme", "max")
        order = sorted(range(len(ser.drawn_values)), key=lambda i: ser.drawn_values[i], reverse=(ext != "min"))
        ser.drawn_values[order[1]] = ser.drawn_values[order[0]]
        return _render_mutant("duplicate_tied_probe", "runner-up point made equal to the peak", it, c, s)
    return None


def m_duplicate_label(it: Item, c: Ctx) -> Optional[Mutant]:
    t, s = it[0], _spec_copy(it)
    pt, wid = t.probe_type, t.meta.get("widget_id")
    if _is_audit(t) or not wid:
        return None
    w = s.widget(wid)
    if pt in ("bar_read_value", "bar_compare") and isinstance(w, BarChart):
        tgt = t.meta.get("category") or t.meta.get("a")
        other = _other(c.rng, w.categories, tgt)
        w.categories[w.categories.index(other)] = tgt
        return _render_mutant("duplicate_label", f"category {other!r} renamed to {tgt!r}", it, c, s)
    if pt == "table_lookup" and isinstance(w, TableWidget):
        tgt = t.meta["row"]
        other = _other(c.rng, w.row_labels[:-1] if w.total_row else w.row_labels, tgt)
        w.row_labels[w.row_labels.index(other)] = tgt
        return _render_mutant("duplicate_label", f"row {other!r} renamed to {tgt!r}", it, c, s)
    if pt in ("status_colour_of",) and isinstance(w, StatusPanel):
        tgt = t.meta["item"]
        other = _other(c.rng, [i.name for i in w.items], tgt)
        [i for i in w.items if i.name == other][0].name = tgt
        return _render_mutant("duplicate_label", f"status item {other!r} renamed to {tgt!r}", it, c, s)
    return None


def m_blank_target(it: Item, c: Ctx) -> Optional[Mutant]:
    """Probe whose panel became blank (unanswerable), or a clean dashboard with a blanked panel."""
    t, s = it[0], _spec_copy(it)
    if _is_audit(t):
        if not _truth(t).consistent:
            return None
        cands = [w for w in s.widgets if w.kind in ("bar", "line", "table") and not w.blank]
        if not cands:
            return None
        w = cands[int(c.rng.integers(len(cands)))]
        w.blank = True
        return _render_mutant("blank_target_panel", f"panel {w.title!r} blanked on a clean dashboard", it, c, s)
    wid = t.meta.get("widget_id")
    if not wid:
        return None
    s.widget(wid).blank = True
    return _render_mutant("blank_target_panel", f"probed panel {s.widget(wid).title!r} blanked", it, c, s)


def m_status_on_threshold(it: Item, c: Ctx) -> Optional[Mutant]:
    """Hard tier only: a status value in the TEXT LAYER moved onto its printed threshold, so the printed rule
    cannot decide the colour. Only the independent margin check (``evidence_sufficiency``) can see this: the spec,
    the pixels and the stored answer are untouched."""
    import re

    t, s, m, _ = it
    if tier_of(t.meta) != HARD or not _is_audit(t) or not _truth(t).consistent:
        return None
    panels = [w for w in s.widgets if isinstance(w, StatusPanel) and not w.blank]
    if not panels:
        return None
    w = panels[int(c.rng.integers(len(panels)))]
    vals = sorted((i for i, x in enumerate(m.texts) if x.widget_id == w.id and x.role == "status_value"),
                  key=lambda i: m.texts[i].bbox[1])
    names = sorted((x for x in m.texts if x.widget_id == w.id and x.role == "status_name"), key=lambda x: x.bbox[1])
    if len(vals) != len(w.items) or [n.text for n in names] != [i.name for i in w.items]:
        return None
    k = int(c.rng.integers(len(vals)))
    thr = w.items[k].threshold_warn if c.rng.random() < 0.5 else w.items[k].threshold_alert
    old = m.texts[vals[k]].text
    new = re.sub(r"\d+(?:\.\d+)?", f"{thr:.1f}", old, count=1)
    if new == old:
        return None
    m2 = m.model_copy(deep=True)
    m2.texts[vals[k]] = m2.texts[vals[k]].model_copy(update={"text": new})
    return _mut("status_value_on_threshold", f"printed status value {old!r} -> {new!r} (on its threshold)", it, meta=m2)


def _shift_pair(a: float, b: float, gap: float, a_wins: bool) -> tuple[float, float]:
    """New (a, b) with the same sum and ``a - b == +-gap``: the answer is formally unchanged, the gap tiny."""
    tot = round(a + b)  # drawn values are whole numbers: keep them whole and keep the sum exactly
    hi = int(round((tot + gap) / 2))
    return (float(hi), float(tot - hi)) if a_wins else (float(tot - hi), float(hi))


def m_probe_gap_below_floor(it: Item, c: Ctx) -> Optional[Mutant]:
    """Hard tier only: the decisive top-2 gap of a bar / line probe shrunk to 2.5% of the axis (4-8 px), below
    the hard tier's floor but not a tie. The pair keeps its sum, so the spec stays internally consistent and only
    the independent gap measurement (``evidence_sufficiency``) can reject it."""
    t, s = it[0], _spec_copy(it)
    pt, wid = t.probe_type, t.meta.get("widget_id")
    if tier_of(t.meta) != HARD or _is_audit(t) or not wid:
        return None
    w = s.widget(wid)
    if pt == "bar_argmax" and isinstance(w, BarChart):
        ext = t.meta.get("extreme", "max")
        order = sorted(range(len(w.drawn_values)), key=lambda i: w.drawn_values[i], reverse=(ext != "min"))
        a, b = order[0], order[1]
        new = _shift_pair(w.drawn_values[a], w.drawn_values[b], 0.025 * w.y_max, a_wins=(ext != "min"))
        w.drawn_values[a], w.drawn_values[b] = new
        desc = "runner-up bar moved to 2.5% of the axis from the winner"
    elif pt == "bar_compare" and isinstance(w, BarChart):
        ia, ib = w.categories.index(t.meta["a"]), w.categories.index(t.meta["b"])
        new = _shift_pair(w.drawn_values[ia], w.drawn_values[ib], 0.025 * w.y_max, a_wins=(t.answer.value is True))
        w.drawn_values[ia], w.drawn_values[ib] = new
        desc = "compared bars moved to 2.5% of the axis apart"
    elif pt == "line_peak" and isinstance(w, LineChart):
        ser = [x for x in w.series if x.name == t.meta["series"]][0]
        ext = t.meta.get("extreme", "max")
        order = sorted(range(len(ser.drawn_values)), key=lambda i: ser.drawn_values[i], reverse=(ext != "min"))
        a, b = order[0], order[1]
        new = _shift_pair(ser.drawn_values[a], ser.drawn_values[b], 0.025 * (w.y_max - w.y_min), a_wins=(ext != "min"))
        ser.drawn_values[a], ser.drawn_values[b] = new
        desc = "runner-up point moved to 2.5% of the axis from the peak"
    else:
        return None
    return _render_mutant("probe_gap_below_tier_floor", desc, it, c, s)


def _inject(kind: FaultType) -> Callable[[Item, Ctx], Optional[Mutant]]:
    def fn(it: Item, c: Ctx) -> Optional[Mutant]:
        from dashguard.faults import applicable, inject_fault

        t, s = it[0], it[1]
        tier = tier_of(t.meta)  # a missed fault of the task's own tier (hard faults are the subtle ones)
        if not _is_audit(t) or not _truth(t).consistent or not applicable(s, kind, tier):
            return None
        s2, _rec = inject_fault(s, kind, int(c.rng.integers(1, 10_000)), tier)
        s2.spec_id = s.spec_id
        p, meta = c.render(s2)
        return _mut(f"missed_fault[{kind.value}]", f"{kind.value} injected into a dashboard answered 'consistent'", it,
                    spec=s2, meta=meta, path=p)
    return fn


# =========================================================================== registry and runner
MUTATORS: list[tuple[str, Callable[[Item, Ctx], Optional[Mutant]], bool]] = [
    # (kind label, function, expensive = needs re-render)
    ("number_wrong_beyond_tolerance", m_number_wrong, False),
    ("choice_wrong_option", m_choice_wrong, False),
    ("count_wrong", m_count_wrong, False),
    ("bool_flipped", m_bool_flipped, False),
    ("audit_wrong_faulty_widget", m_audit_wrong_widget, False),
    ("audit_wrong_widget_record_consistent", m_audit_wrong_widget_rec, False),
    ("audit_wrong_faulty_element", m_audit_wrong_element, False),
    ("audit_wrong_fault_type", m_audit_wrong_type, False),
    ("audit_wrong_fault_type_record_consistent", m_audit_wrong_type_rec, False),
    ("audit_consistent_flag_flipped", m_flag_flipped, False),
    ("audit_faulty_labelled_clean", m_faulty_as_clean, False),
    ("audit_clean_labelled_faulty", m_clean_as_faulty, False),
    ("answer_swapped_with_other_task", m_answer_swapped, False),
    ("question_title_renamed_nonexistent", m_question_renamed, False),
    ("fault_record_changed", m_fault_record_changed, False),
    ("image_swapped_other_spec", m_image_swapped, False),
    ("image_swapped_other_spec_hashfixed", m_image_swapped_fixed, False),
    ("fault_removed_from_image", _twin_swap, False),
    ("pixel_tamper", m_pixel_tamper, False),
    ("pixel_tamper_hashfixed", m_pixel_tamper_fixed, False),
    ("meta_text_tampered", m_meta_text_tampered, False),
    ("spec_tamper_after_render", m_spec_tamper, False),
    ("spec_tamper_after_render_hashfixed", m_spec_tamper_fixed, False),
    ("fault_magnitude_below_threshold", m_subtle_fault, True),
    ("duplicate_tied_probe", m_tie, True),
    ("duplicate_label", m_duplicate_label, True),
    ("blank_target_panel", m_blank_target, True),
] + [(f"missed_fault[{k.value}]", _inject(k), True) for k in FAULTS] + [
    # hard-tier mutants (return None on standard tasks, so the standard suite is unchanged); keep appended last
    ("status_value_on_threshold", m_status_on_threshold, False),
    ("probe_gap_below_tier_floor", m_probe_gap_below_floor, True),
]


def _run_kinds(items: list[Item], seed: int, kinds: list[int], max_per_kind: int, max_per_kind_render: int) -> dict:
    """Run the mutators with the given indices into ``MUTATORS``. Each kind draws from its own rng stream
    (seed, kind index), so the result of a kind does not depend on which other kinds run in the same process."""
    tmp = Path(tempfile.mkdtemp(prefix="dashguard_mut_"))
    try:
        base_ok: dict[str, bool] = {}

        def baseline(it: Item) -> bool:
            k = it[0].task_id
            if k not in base_ok:
                base_ok[k] = validate_task(it[0], it[1], it[2], it[3], it[0].fault).passed
            return base_ok[k]

        by: dict[str, dict] = defaultdict(lambda: {"n": 0, "caught": 0})
        caught_by: Counter = Counter()
        survivors: list[tuple[int, str]] = []
        order = list(range(len(items)))
        for ki in kinds:
            label, fn, expensive = MUTATORS[ki]
            rng = np.random.default_rng([seed, ki])
            c = Ctx(list(items), rng, tmp)
            cap = max_per_kind_render if expensive else max_per_kind
            made = 0
            for i in rng.permutation(order):
                if made >= cap:
                    break
                it = items[int(i)]
                try:
                    mu = fn(it, c)
                except Exception:  # noqa: BLE001 - an inapplicable / failed mutator is skipped, not counted
                    mu = None
                if mu is None or not baseline(it):
                    continue
                rep = validate_task(mu.task, mu.spec, mu.meta, mu.path, mu.fault)
                made += 1
                by[mu.name]["n"] += 1
                if not rep.passed:
                    by[mu.name]["caught"] += 1
                    caught_by[next((ch.name for ch in rep.checks if not ch.passed and ch.severity == "error"), "?")] += 1
                else:
                    survivors.append((ki, f"{mu.name} | {mu.task.task_id} | {mu.desc}"))
        return {"by": {k: dict(v) for k, v in by.items()}, "caught_by": dict(caught_by), "survivors": survivors,
                "base_ok": base_ok}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run_kinds_star(args: tuple) -> dict:
    return _run_kinds(*args)


def run_mutation_suite(items: list[Item], seed: int = 0, max_per_kind: int = 30, max_per_kind_render: int = 12,
                       workers: int = 1) -> dict:
    """Corrupt tasks in >= 25 ways, run ``validate_task`` on every mutant and report how many were rejected.

    ``items`` are ``(Task, spec, meta, image_path)``. Items that do not validate cleanly themselves are skipped
    (reported as ``baseline_rejected``). Returns ``{"n_mutants", "n_caught", "catch_rate", "by_mutation",
    "survivors", ...}``; ``by_mutation[name] = {"n", "caught"}`` and ``caught_by[check] = n`` counts the first
    failing error check of each caught mutant. The result is deterministic in ``seed`` and identical for any
    ``workers`` (kinds are independent; with ``workers > 1`` they run in a process pool).
    """
    items = list(items)
    n_kinds = len(MUTATORS)
    workers = max(1, min(int(workers), n_kinds))
    jobs = [(items, seed, list(range(w, n_kinds, workers)), max_per_kind, max_per_kind_render) for w in range(workers)]
    if workers == 1:
        parts = [_run_kinds_star(jobs[0])]
    else:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(workers) as ex:
            parts = list(ex.map(_run_kinds_star, jobs))
    by: dict[str, dict] = defaultdict(lambda: {"n": 0, "caught": 0})
    caught_by: Counter = Counter()
    survivors: list[tuple[int, str]] = []
    base_ok: dict[str, bool] = {}
    for part in parts:
        for k, v in part["by"].items():
            by[k]["n"] += v["n"]
            by[k]["caught"] += v["caught"]
        caught_by.update(part["caught_by"])
        survivors += part["survivors"]
        base_ok.update(part["base_ok"])
    n = sum(v["n"] for v in by.values())
    caught = sum(v["caught"] for v in by.values())
    return {
        "n_mutants": n,
        "n_caught": caught,
        "catch_rate": (caught / n) if n else 0.0,
        "by_mutation": {k: dict(v) for k, v in sorted(by.items())},
        "caught_by": dict(sorted(caught_by.items(), key=lambda kv: (-kv[1], kv[0]))),
        "survivors": [t for _, t in sorted(survivors)][:20],
        "baseline_rejected": sorted(k for k, v in base_ok.items() if not v)[:20],
        "n_kinds": len(by),
        "seed": seed,
    }
