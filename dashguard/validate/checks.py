"""The validation checks and ``validate_task``.

Independence: the re-derivation checks (``text_layer_rederivation``, ``pixel_rederivation`` and the
measured part of ``evidence_sufficiency``) take their numbers from ``_audit`` / ``_probes`` /
``_measure``, which read only the PNG pixels and the ``RenderMeta`` text layer / boxes. The spec, the
fault record and the stored answer are only *compared against* the re-derived result here (and in
``spec_valid`` / ``answer_format``, which are consistency checks on those inputs themselves). This file
never imports ``dashguard.tasks`` or ``dashguard.faults``.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image

from dashguard.models import (
    AUDIT_QUESTION, CAPABILITIES, FAULT_VISUAL_DEPENDENCE, AnswerKind, AuditTruth, CheckResult, DashboardSpec,
    FaultRecord, FaultType, RenderMeta, Task, ValidationReport, apply_rep, to_blind_item,
)
from dashguard.render.palette import COLOR_NAMES
from dashguard.tiers import STANDARD, TIERS, tier_of

from . import _audit as A
from . import _img
from . import _measure as M
from . import _probes as P
from ._text import TextLayer, norm, parse_num, quoted_strings

# --------------------------------------------------------------------------- thresholds (see README)
T = dict(
    min_text_height_px=8.0,  # bbox height of a text item (axis titles: width); cap height at 11.5 px font is 8.4
    min_contrast=3.0,  # WCAG contrast ratio of text ink vs its background
    overlap_tol_px=2.0,  # text boxes may overlap by <= 2 px in either direction (layout box vs ink slack)
    panel_tol_px=1.0,  # text box may exceed its panel by this much
    canvas_tol_px=1.0,
    blank_min_unique_colours=20,
    blank_min_ink_frac=0.05,
    # tier-dependent acceptance thresholds (standard tier values; the table is dashguard/tiers.py ``Accept``):
    min_rel_diff=TIERS[STANDARD].accept.min_rel_diff,  # value_mismatch visibility (relative difference of two printed numbers)
    min_label_gap_px=TIERS[STANDARD].accept.min_label_gap_px,  # label_geometry visibility in REAL pixels ...
    min_label_gap_frac=TIERS[STANDARD].accept.min_label_gap_frac,  # ... and as a fraction of the labelled axis
    min_swatch_dist=TIERS[STANDARD].accept.min_swatch_dist,  # legend_swap: RGB distance between the swapped swatch and the line colour
    geometry_agree_frac=TIERS[STANDARD].accept.geometry_agree_frac,  # measured vs answer for NUMBER probes: within this share of tolerance
    min_status_margin=TIERS[STANDARD].accept.min_status_margin,  # status value vs printed thresholds (0 = not checked)
    spec_bar_tol_px=1.5,  # measured bar height vs the spec's drawn value
    spec_point_tol_frac=0.02,  # measured line point vs the spec's drawn value, share of the axis
    evidence_min_ink_frac=0.02,  # an evidence panel must have at least this share of content pixels
)

def thresholds_for(task: Task) -> dict:
    """Acceptance thresholds of the task's tier (``task.meta["tier"]``; absent = standard) on top of ``T``.

    The hard tier relaxes visibility floors that its subtler faults would otherwise violate, never below the
    resolution of the pixel measurement (see ``dashguard.tiers.accept_floors_ok`` and the validate README)."""
    a = TIERS[tier_of(task.meta)].accept
    return {**T, "min_rel_diff": a.min_rel_diff, "min_label_gap_px": a.min_label_gap_px,
            "min_label_gap_frac": a.min_label_gap_frac, "min_swatch_dist": a.min_swatch_dist,
            "geometry_agree_frac": a.geometry_agree_frac, "min_status_margin": a.min_status_margin,
            "min_gap_px": a.probe_min_gap_px, "table_min_rel_gap": a.table_min_rel_gap,
            "count_min_margin_frac": a.count_min_margin_frac}


FAULT_NAMES = [f.value for f in FaultType if f is not FaultType.NONE]
PIXEL_FAULTS = ("label_geometry_mismatch", "status_threshold_mismatch", "legend_swap")
TEXT_FAULTS = ("value_mismatch", "blank_panel")
TEXT_PROBES = ("read_kpi", "table_lookup", "table_argmax", "table_count_above")


def _res(name: str, ok: bool, detail: str = "", severity: str = "error") -> CheckResult:
    return CheckResult(name=name, passed=bool(ok), severity=severity, detail=detail[:900])


class Ctx:
    """Lazily computed shared state of one validation (image, text layer, independent audit, probe derivation)."""

    def __init__(self, task: Task, spec: DashboardSpec, meta: RenderMeta, image_path, fault: Optional[FaultRecord]):
        self.task, self.spec, self.meta, self.path, self.fault = task, spec, meta, image_path, fault
        self.th = thresholds_for(task)
        self._arr: Any = None
        self._arr_err: Optional[str] = None
        self._tl: Optional[TextLayer] = None
        self._audit: Optional[A.AuditResult] = None
        self._derived: Optional[P.Derived] = None

    @property
    def arr(self) -> Optional[np.ndarray]:
        if self._arr is None and self._arr_err is None:
            try:
                self._arr = _img.load_rgb(self.path)
            except Exception as e:  # noqa: BLE001
                self._arr_err = f"{type(e).__name__}: {e}"
        return self._arr

    @property
    def tl(self) -> TextLayer:
        if self._tl is None:
            self._tl = TextLayer(self.meta)
        return self._tl

    @property
    def audit(self) -> A.AuditResult:
        if self._audit is None:
            self._audit = A.audit_artifacts(self.meta, self.arr, self.tl)
        return self._audit

    @property
    def derived(self) -> P.Derived:
        if self._derived is None:
            self._derived = P.rederive(self.task.probe_type or "", self.task.question, self.meta, self.arr, self.tl,
                                       self.th)
        return self._derived

    @property
    def truth(self) -> Optional[AuditTruth]:
        try:
            return AuditTruth.model_validate(self.task.answer.value)
        except Exception:  # noqa: BLE001
            return None


_NO_IMAGE = "not verifiable: image could not be decoded"


# --------------------------------------------------------------------------- 1. spec_valid
_VIOLATION_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("blank_panel", re.compile(r"widget is blank")),
    ("label_geometry_mismatch", re.compile(r"printed label '|drawn values sum to|is not representable with")),
    ("status_threshold_mismatch", re.compile(r"true_state=")),
    ("legend_swap", re.compile(r"legend \[")),
    ("value_mismatch", re.compile(r"rep\.value|KPI value|total of column|ratio column|cell value|cell text|"
                                  r"annotation '|printed_text")),
]


def classify_violations(violations: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for v in violations:
        for name, pat in _VIOLATION_PATTERNS:
            if pat.search(v):
                out.setdefault(name, []).append(v)
                break
        else:
            out.setdefault("other", []).append(v)
    return out


def undo_fault(spec: DashboardSpec, fault: FaultRecord) -> DashboardSpec:
    """Copy of ``spec`` with the declared fault reverted, built from ``fault.details`` (raises KeyError/ValueError
    when the record lacks what is needed)."""
    s = spec.model_copy(deep=True)
    d = fault.details
    ft = fault.fault_type
    if ft is FaultType.VALUE_MISMATCH:
        rep = s.redundancy_groups[int(d["group_index"])].reps[int(d["rep_index"])]
        apply_rep(s, rep, float(d["true_value"]))
    elif ft is FaultType.LABEL_GEOMETRY_MISMATCH:
        w = s.widget(fault.widget_id)
        i = int(d["index"])
        w.drawn_values[i] = float(d["original_drawn_value"])
        w.printed_labels[i] = str(d["original_label"])
    elif ft is FaultType.BLANK_PANEL:
        s.widget(fault.widget_id).blank = False
    elif ft is FaultType.STATUS_THRESHOLD_MISMATCH:
        item = [i for i in s.widget(fault.widget_id).items if i.name == d["item"]][0]
        item.drawn_state = item.true_state
    elif ft is FaultType.LEGEND_SWAP:
        names = d["swapped_names"]
        ent = [e for e in s.widget(fault.widget_id).legend if e.name in names]
        if len(ent) != 2:
            raise ValueError("swapped legend entries not found")
        ent[0].color_key, ent[1].color_key = ent[1].color_key, ent[0].color_key
    return s


def check_spec_valid(c: Ctx) -> CheckResult:
    from dashguard.scenario import check_clean_invariants

    spec, task, fault = c.spec, c.task, c.fault
    problems: list[str] = []
    try:
        DashboardSpec.model_validate(spec.model_dump(mode="json"))
        Task.model_validate(task.model_dump(mode="json"))
        RenderMeta.model_validate(c.meta.model_dump(mode="json"))
    except Exception as e:  # noqa: BLE001
        return _res("spec_valid", False, f"pydantic validation failed: {str(e)[:300]}")
    if task.spec_id != spec.spec_id:
        problems.append(f"task.spec_id {task.spec_id!r} != spec.spec_id {spec.spec_id!r}")
    viol = check_clean_invariants(spec)
    ftype = fault.fault_type if fault is not None else FaultType.NONE
    if ftype is FaultType.NONE:
        if viol:
            problems.append(f"clean spec violates {len(viol)} invariants, e.g. {viol[0]}")
        note = "clean spec: 0 invariant violations"
    else:
        cls = classify_violations(viol)
        stray = sorted(k for k in cls if k != ftype.value)
        if stray:
            problems.append(f"violations of other kinds than the declared {ftype.value}: "
                            + "; ".join(f"{k}: {cls[k][0]}" for k in stray))
        hidden = ftype is FaultType.LABEL_GEOMETRY_MISMATCH and fault.widget_id is not None and \
            _labels_hidden(spec, fault.widget_id)
        if not cls.get(ftype.value) and not hidden:
            problems.append(f"declared {ftype.value} but the spec shows no matching invariant violation")
        if fault.widget_id is not None:
            try:
                w = spec.widget(fault.widget_id)
                if w.title != fault.widget_title:
                    problems.append(f"fault.widget_title {fault.widget_title!r} != spec title {w.title!r}")
            except KeyError:
                problems.append(f"fault widget {fault.widget_id!r} is not in the spec")
        ids = {w.id for w in spec.widgets}
        miss = [i for i in fault.evidence_widget_ids if i not in ids]
        if miss:
            problems.append(f"evidence widgets {miss} are not in the spec")
        if ftype is FaultType.VALUE_MISMATCH:
            problems += _value_record_problems(spec, fault)
        try:
            clean = undo_fault(spec, fault)
            left = check_clean_invariants(clean)
            if left:
                problems.append(f"spec with the declared fault reverted still violates: {left[0]}")
            if clean.model_dump() == spec.model_dump():
                problems.append("reverting the declared fault changes nothing: the fault is not present in the spec")
        except (KeyError, ValueError, IndexError, TypeError, AttributeError) as e:
            problems.append(f"declared fault cannot be reverted ({type(e).__name__}: {e})")
        note = f"spec = clean + declared {ftype.value} ({len(viol)} violations, all of that kind)"
    return _res("spec_valid", not problems, "; ".join(problems) or note)


def _value_record_problems(spec: DashboardSpec, fault: FaultRecord) -> list[str]:
    """The corrupted copy named by the record must be the redundancy-group slot the fault points at."""
    out: list[str] = []
    try:
        g = spec.redundancy_groups[int(fault.details["group_index"])]
        rep = g.reps[int(fault.details["rep_index"])]
    except (KeyError, IndexError, TypeError, ValueError):
        return ["value_mismatch record does not name a valid redundancy group / rep"]
    if rep.widget_id != fault.widget_id:
        out.append(f"fault widget {fault.widget_id!r} is not the widget of the corrupted rep ({rep.widget_id!r})")
    if fault.details.get("metric_id") != g.metric_id:
        out.append(f"fault metric {fault.details.get('metric_id')!r} != group metric {g.metric_id!r}")
    others = {r.widget_id for r in g.reps if r is not rep}
    if set(fault.evidence_widget_ids) != others:
        out.append(f"evidence widgets {sorted(fault.evidence_widget_ids)} != the agreeing copies {sorted(others)}")
    return out


def _labels_hidden(spec: DashboardSpec, wid: str) -> bool:
    try:
        return not getattr(spec.widget(wid), "show_value_labels", True)
    except KeyError:
        return False


# --------------------------------------------------------------------------- 2. image_integrity
def check_image_integrity(c: Ctx) -> CheckResult:
    problems: list[str] = []
    p = Path(str(c.path))
    if not p.is_file():
        return _res("image_integrity", False, f"image file {p} does not exist")
    data = p.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != c.meta.image_sha256:
        problems.append("sha256 of the file != meta.image_sha256")
    if c.meta.spec_pixel_hash != c.spec.pixel_hash():
        problems.append("meta.spec_pixel_hash != spec.pixel_hash() (spec changed after rendering)")
    if c.meta.spec_id != c.spec.spec_id:
        problems.append(f"meta.spec_id {c.meta.spec_id!r} != spec.spec_id {c.spec.spec_id!r}")
    try:
        with Image.open(p) as im:
            fmt, size = im.format, im.size
        if fmt != "PNG":
            problems.append(f"image format is {fmt}, expected PNG")
        want = (c.spec.canvas.width, c.spec.canvas.height)
        if size != want:
            problems.append(f"image size {size} != canvas {want}")
        if (c.meta.width, c.meta.height) != want:
            problems.append(f"meta size {(c.meta.width, c.meta.height)} != canvas {want}")
        arr = c.arr
        if arr is None:
            problems.append(f"PNG does not decode: {c._arr_err}")
        else:
            sub = arr[::4, ::4]
            uniq = len(np.unique(_img.pack(sub).ravel()))
            bg = _img.mode_colour(sub)
            ink = float((_img.l1(sub, bg) > 30).mean())
            if uniq < T["blank_min_unique_colours"] or ink < T["blank_min_ink_frac"]:
                problems.append(f"image looks blank ({uniq} colours, {ink:.1%} non-background pixels)")
    except Exception as e:  # noqa: BLE001
        problems.append(f"PNG does not decode: {type(e).__name__}: {e}")
    if Path(c.task.image_path).stem and Path(c.task.image_path).stem != c.spec.spec_id:
        problems.append(f"task.image_path stem {Path(c.task.image_path).stem!r} != spec_id {c.spec.spec_id!r}")
    return _res("image_integrity", not problems, "; ".join(problems) or "sha256, pixel hash, size and content ok")


# --------------------------------------------------------------------------- 3. layout_legibility
def check_layout(c: Ctx) -> CheckResult:
    meta, arr = c.meta, c.arr
    problems: list[str] = []
    W, H = meta.width, meta.height
    tol = T["canvas_tol_px"]
    texts = meta.texts
    panels = {w.widget_id: w.bbox for w in meta.widgets}
    if not texts:
        return _res("layout_legibility", False, "text layer is empty")
    for it in texts:
        b = it.bbox
        if b[0] < -tol or b[1] < -tol or b[2] > W + tol or b[3] > H + tol:
            problems.append(f"text {it.text!r} outside the canvas")
        h, w = b[3] - b[1], b[2] - b[0]
        size = min(h, w) if it.role == "axis_title" else h
        if size < T["min_text_height_px"]:
            problems.append(f"text {it.text!r} is only {size:.1f} px tall")
        if it.widget_id in panels:
            p, pt = panels[it.widget_id], T["panel_tol_px"]
            if b[0] < p[0] - pt or b[1] < p[1] - pt or b[2] > p[2] + pt or b[3] > p[3] + pt:
                problems.append(f"text {it.text!r} is clipped by / sticks out of its panel")
        if "…" in it.text:
            problems.append(f"text {it.text!r} is ellipsized")
    ot = T["overlap_tol_px"]
    n = len(texts)
    order = sorted(range(n), key=lambda i: texts[i].bbox[0])
    for ai in range(n):
        a = texts[order[ai]].bbox
        for bi in range(ai + 1, n):
            b = texts[order[bi]].bbox
            if b[0] >= a[2] - ot:
                break
            ix, iy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if ix > ot and iy > ot:
                problems.append(f"text boxes overlap by {ix:.0f}x{iy:.0f} px: {texts[order[ai]].text!r} / "
                                f"{texts[order[bi]].text!r}")
    if arr is None:
        problems.append(_NO_IMAGE)
    else:
        low, empty = [], []
        for it in texts:
            ink, bg, cov = _img.ink_colour(arr, it.bbox)
            if cov == 0.0:
                empty.append(it.text)
            elif _img.contrast_ratio(ink, bg) < T["min_contrast"]:
                low.append(it.text)
        if empty:
            problems.append(f"{len(empty)} text layer items have no ink in the image, e.g. {empty[0]!r}")
        if low:
            problems.append(f"{len(low)} texts have contrast below {T['min_contrast']}:1, e.g. {low[0]!r}")
    return _res("layout_legibility", not problems,
                "; ".join(problems[:6]) or f"{len(texts)} text items: inside canvas and panels, no overlaps, "
                f"height >= {T['min_text_height_px']:g} px, ink present, contrast >= {T['min_contrast']:g}:1")


# --------------------------------------------------------------------------- helpers: compare with the answer
def _title_ok(c: Ctx, f: A.Finding, truth: AuditTruth) -> bool:
    names = [truth.faulty_widget or ""] + list(truth.widget_aliases)
    return norm(f.widget_title) in {norm(n) for n in names}


def _element_ok(f: A.Finding, truth: AuditTruth) -> bool:
    if truth.faulty_element is None:
        return True
    if not f.elements:
        return False
    return norm(truth.faulty_element) in {norm(e) for e in f.elements}


def _audit_agreement(c: Ctx, types: tuple[str, ...]) -> tuple[bool, list[str]]:
    """Compare the independent findings of the given defect types with the audit answer."""
    truth = c.truth
    if truth is None:
        return False, ["audit answer is not a valid AuditTruth"]
    mine = [f for f in c.audit.findings if f.fault_type in types]
    msgs: list[str] = []
    want = truth.fault_type.value
    if want in types:
        if len(mine) != 1:
            return False, [f"answer says {want} on {truth.faulty_widget!r} but the artifacts show "
                           f"{len(mine)} {'/'.join(types)} finding(s)"
                           + (": " + "; ".join(f"{f.fault_type} {f.detail}" for f in mine) if mine else "")]
        f = mine[0]
        if f.fault_type != want:
            return False, [f"answer says {want} but the artifacts show {f.fault_type}: {f.detail}"]
        if not _title_ok(c, f, truth):
            msgs.append(f"faulty widget: answer {truth.faulty_widget!r}, artifacts {f.widget_title!r}")
        if not _element_ok(f, truth):
            msgs.append(f"element: answer {truth.faulty_element!r}, artifacts {f.elements}")
        if not msgs:
            return True, [f"re-derived {want} on {f.widget_title!r}: {f.detail}"]
        return False, msgs
    if mine:
        return False, [f"answer says {want if want != 'none' else 'consistent'} but the artifacts show "
                       + "; ".join(f"{f.fault_type} on {f.widget_title!r} ({f.detail})" for f in mine)]
    return True, [f"no {'/'.join(types)} found in the artifacts, as the answer implies"]


def _compare_probe(c: Ctx, d: P.Derived) -> tuple[bool, str]:
    a = c.task.answer
    if not d.ok:
        return False, f"could not re-derive: {d.detail}"
    v = d.value
    if a.kind is AnswerKind.NUMBER:
        try:
            ref, tol = float(a.value), float(a.tolerance_abs if a.tolerance_abs is not None else 0.0)
        except (TypeError, ValueError):
            return False, f"answer value {a.value!r} is not a number"
        slack = max(tol, 1e-9)
        lim = slack * (c.th["geometry_agree_frac"] if d.kind == "pixel" else 1.0)
        ok = abs(float(v) - ref) <= lim + 1e-9
        return ok, f"re-derived {v:.4g} vs answer {ref:.4g} (allowed +-{lim:.3g}); {d.detail}"
    if a.kind is AnswerKind.COUNT:
        try:
            return int(v) == int(a.value), f"re-derived {v} vs answer {a.value}; {d.detail}"
        except (TypeError, ValueError):
            return False, f"answer value {a.value!r} is not a count"
    if a.kind is AnswerKind.BOOL:
        return bool(v) == (a.value is True), f"re-derived {v} vs answer {a.value}; {d.detail}"
    accepted = {norm(a.value)} | {norm(x) for x in a.accepted}
    return norm(v) in accepted, f"re-derived {v!r} vs answer {a.value!r}; {d.detail}"


# --------------------------------------------------------------------------- 4. text_layer_rederivation
def check_text_rederivation(c: Ctx) -> CheckResult:
    name, task = "text_layer_rederivation", c.task
    if c.arr is None:
        return _res(name, False, _NO_IMAGE)
    if task.family == "audit":
        ok, msgs = _audit_agreement(c, TEXT_FAULTS)
        truth = c.truth
        if ok and truth is not None and truth.fault_type is FaultType.VALUE_MISMATCH and c.fault is not None:
            f = c.audit.of("value_mismatch")[0]
            det = c.fault.details
            shown, true = det.get("shown_value"), det.get("true_value")
            if shown is not None and true is not None:
                if abs(f.metrics["shown"] - float(shown)) > 0.5 or abs(f.metrics["consensus"] - float(true)) > 0.5:
                    return _res(name, False, f"printed odd value {f.metrics['shown']:g} / consensus "
                                f"{f.metrics['consensus']:g} disagree with the fault record ({shown} / {true})")
        return _res(name, ok, "; ".join(msgs))
    if task.probe_type in TEXT_PROBES:
        ok, msg = _compare_probe(c, c.derived)
        return _res(name, ok, msg)
    return _res(name, True, f"n/a: probe '{task.probe_type}' is derived from pixels (see pixel_rederivation)")


# --------------------------------------------------------------------------- 5. pixel_rederivation
def _spec_vs_pixels(c: Ctx) -> list[str]:
    """Compare what the spec says is drawn with what the pixels show (catches a spec edited after rendering)."""
    arr, tl, spec, meta = c.arr, c.tl, c.spec, c.meta
    out: list[str] = []
    for w in spec.widgets:
        if w.blank:
            continue
        if w.kind == "bar" and not w.horizontal:
            bm = M.measure_bar_chart(arr, tl, w.id)
            if bm is None or bm.problems:
                out.append(f"{w.title!r}: bars not measurable ({None if bm is None else bm.problems})")
                continue
            by_cat = {norm(b.category): b for b in bm.bars}
            for cat, dv in zip(w.categories, w.drawn_values):
                b = by_cat.get(norm(cat))
                if b is None:
                    out.append(f"{w.title!r}: bar {cat!r} not found in the image")
                elif abs(b.value - dv) * bm.axis.px_per_unit > T["spec_bar_tol_px"]:
                    out.append(f"{w.title!r}: bar {cat!r} spec height {dv:g} but pixels read {b.value:.0f}")
        elif w.kind == "status":
            rows = {norm(r[0]): r for r in A.status_rows(tl, arr, meta, w.id)}
            for it in w.items:
                r = rows.get(norm(it.name))
                if r is None or r[2] is None:
                    out.append(f"{w.title!r}: light of {it.name!r} not found")
                elif r[2] != it.drawn_state:
                    out.append(f"{w.title!r}: {it.name!r} spec drawn_state {it.drawn_state} but pixels show {r[2]}")
        elif w.kind == "line":
            lm = M.measure_line_chart(arr, tl, w.id)
            if lm is None:
                out.append(f"{w.title!r}: line chart not measurable")
                continue
            # series colours: end label word must be the palette word of the series colour key
            for s in w.series:
                word = lm.series_word.get(s.name)
                want = COLOR_NAMES.get(spec.theme.name, COLOR_NAMES["light"]).get(s.color_key)
                if word is None:
                    out.append(f"{w.title!r}: no end label for series {s.name!r}")
                elif want is not None and word != want:
                    out.append(f"{w.title!r}: series {s.name!r} spec colour {want} but its end label is {word}")
            rows = {norm(r[0]): r for r in A.legend_rows(tl, arr, meta, w.id)}
            for e in w.legend:
                r = rows.get(norm(e.name))
                want = COLOR_NAMES.get(spec.theme.name, COLOR_NAMES["light"]).get(e.color_key)
                if r is not None and want is not None and r[1] != want:
                    out.append(f"{w.title!r}: legend swatch of {e.name!r} spec colour {want} but pixels show {r[1]}")
            span = (lm.axis.ticks[-1][0] - lm.axis.ticks[0][0])
            for s in w.series:
                pts = lm.points.get(s.name, [])
                for i, (p, v) in enumerate(zip(pts, s.drawn_values)):
                    if p is not None and p.area >= 36 and abs(p.value - v) > T["spec_point_tol_frac"] * span:
                        out.append(f"{w.title!r}: point {s.name!r}[{i}] spec {v:g} but pixels read {p.value:.0f}")
    return out


def check_pixel_rederivation(c: Ctx) -> CheckResult:
    name, task = "pixel_rederivation", c.task
    if c.arr is None:
        return _res(name, False, _NO_IMAGE)
    msgs: list[str] = []
    ok = True
    if task.family == "audit":
        ok, m = _audit_agreement(c, PIXEL_FAULTS)
        msgs += m
        truth = c.truth
        if ok and truth is not None and c.fault is not None and truth.fault_type.value in PIXEL_FAULTS:
            ok, extra = _fault_details_vs_pixels(c)
            if not ok or extra:
                msgs.append(extra)
    elif task.probe_type not in TEXT_PROBES:
        ok, msg = _compare_probe(c, c.derived)
        msgs.append(msg)
    else:
        msgs.append(f"probe '{task.probe_type}' is a text-layer probe (checked in text_layer_rederivation)")
    sp = _spec_vs_pixels(c)
    if sp:
        ok = False
        msgs.append(f"spec disagrees with the pixels in {len(sp)} places, e.g. {sp[0]}")
    else:
        msgs.append("spec geometry (bar heights, light states, legend and line colours, line points) matches the pixels")
    return _res(name, ok, "; ".join(msgs))


def _fault_details_vs_pixels(c: Ctx) -> tuple[bool, str]:
    """Measured values vs the fault record's own numbers (the record is compared, never used to measure)."""
    truth, det = c.truth, c.fault.details
    ft = truth.fault_type.value
    f = c.audit.of(ft)[0]
    try:
        if ft == "label_geometry_mismatch":
            printed, drawn = float(det["printed_value"]), float(det["drawn_value"])
            mp, mm = f.metrics["printed"], f.metrics["measured"]
            ppu = f.metrics["gap_px"] / max(abs(mp - mm), 1e-9)  # pixels per value unit of this chart
            if abs(mp - printed) > 0.5 or abs(mm - drawn) * ppu > 2.5:
                return False, f"measured printed {mp:g} / drawn {mm:.0f} vs record {printed:g} / {drawn:g}"
        elif ft == "status_threshold_mismatch":
            if f.metrics["pixel_state"] != det.get("drawn_state") or f.metrics["rule_state"] != det.get("true_state"):
                return False, (f"measured light {f.metrics['pixel_state']} / rule state {f.metrics['rule_state']} vs "
                               f"record drawn {det.get('drawn_state')} / true {det.get('true_state')}")
        elif ft == "legend_swap":
            if {norm(x) for x in f.elements} != {norm(x) for x in det.get("swapped_names", [])}:
                return False, f"mismatched series {f.elements} vs record {det.get('swapped_names')}"
    except (KeyError, TypeError, ValueError) as e:
        return False, f"fault record lacks details to compare ({type(e).__name__}: {e})"
    return True, ""


# --------------------------------------------------------------------------- 6. evidence_sufficiency
def _panel_content(c: Ctx, wid: str) -> tuple[bool, str]:
    tl = c.tl
    if wid not in tl.panel:
        return False, "panel missing from the render metadata"
    content = [i for i in tl.of(wid) if i.role != "title"]
    ink = M.panel_is_empty(c.arr, tl, wid) if c.arr is not None else None
    if not content or ink is None or ink < T["evidence_min_ink_frac"]:
        return False, f"panel is blank or nearly empty ({len(content)} content texts, ink {ink})"
    return True, ""


def check_evidence(c: Ctx) -> CheckResult:
    name, task, fault = "evidence_sufficiency", c.task, c.fault
    if c.arr is None:
        return _res(name, False, _NO_IMAGE)
    problems: list[str] = []
    notes: list[str] = []
    tl = c.tl
    if task.family == "audit":
        truth = c.truth
        if truth is None:
            return _res(name, False, "audit answer is not a valid AuditTruth")
        if truth.fault_type is not FaultType.NONE:
            # the answer must be addressable from the picture: exact printed title, element visible
            hits = [w for w in tl.widget_ids() if norm(tl.title(w)) == norm(truth.faulty_widget or "")]
            if len(hits) != 1:
                problems.append(f"faulty widget title {truth.faulty_widget!r} appears {len(hits)} times as a panel title")
            elif truth.faulty_element is not None:
                strings = {norm(i.text) for i in tl.of(hits[0])}
                if norm(truth.faulty_element) not in strings:
                    problems.append(f"element {truth.faulty_element!r} is not printed in panel {truth.faulty_widget!r}")
            f = _the_finding(c, truth.fault_type.value)
            if f is None:
                problems.append("no re-derived finding to measure the visibility of the fault")
            else:
                problems += _visibility(c, f, truth.fault_type.value, notes)
            if fault is not None:
                for wid in fault.evidence_widget_ids:
                    if wid == fault.widget_id and truth.fault_type is not FaultType.BLANK_PANEL:
                        ok, why = _panel_content(c, wid)
                    elif wid == fault.widget_id:
                        continue
                    else:
                        ok, why = _panel_content(c, wid)
                    if not ok:
                        problems.append(f"evidence widget {wid} ({tl.title(wid)!r}): {why}")
                if not fault.evidence_widget_ids:
                    problems.append("fault record lists no evidence widget")
        else:
            notes.append("clean dashboard: the independent audit finds no defect (see text/pixel checks)")
        margins = c.audit.info.get("status_margins", [])
        if c.th["min_status_margin"] > 0 and margins:  # tiers with borderline status values
            panel, name_, worst = min(margins, key=lambda x: x[2])
            if worst < c.th["min_status_margin"] - 1e-9:
                problems.append(f"printed status value of {name_!r} in {panel!r} sits only {worst:g} from a printed "
                                f"threshold (needs >= {c.th['min_status_margin']:g}): the rule would not decide it")
            else:
                notes.append(f"status values are at least {worst:.2g} from their printed thresholds")
    else:
        d = c.derived
        if d.missing:
            problems.append(f"question names {d.missing} which are not in the text layer")
        if d.ambiguous:
            problems.append(f"question names {d.ambiguous} which appear more than once in the image")
        if d.ok and not d.margin_ok:
            problems.append(f"ambiguous: margin {d.margin:.3g} below the minimum {d.min_margin:g}")
        if d.ok and d.margin is not None:
            notes.append(f"margin {d.margin:.3g} (min {d.min_margin:g})")
        if not d.ok and not d.missing and not d.ambiguous:
            problems.append(f"probe target not measurable: {d.detail}")
        # the probed widget must not be the defective one
        if d.widget_id is not None:
            if fault is not None and fault.widget_id == d.widget_id:
                problems.append("probe widget is the widget affected by the injected fault")
            bad = [f for f in c.audit.findings if f.widget_id == d.widget_id]
            if bad:
                problems.append(f"independent audit finds a defect in the probed widget: {bad[0].detail}")
            ok, why = _panel_content(c, d.widget_id)
            if not ok:
                problems.append(f"probed widget: {why}")
        for q in quoted_strings(task.question):
            if norm(q) not in tl.all_strings():
                problems.append(f"quoted name {q!r} is not printed in the image")
                break
    return _res(name, not problems, "; ".join(problems) or "; ".join(notes) or "evidence ok")


def _the_finding(c: Ctx, ft: str) -> Optional[A.Finding]:
    fs = c.audit.of(ft)
    return fs[0] if len(fs) == 1 else None


def _visibility(c: Ctx, f: A.Finding, ft: str, notes: list[str]) -> list[str]:
    out: list[str] = []
    m, th = f.metrics, c.th
    if ft == "value_mismatch":
        if m["rel_diff"] < th["min_rel_diff"]:
            out.append(f"printed numbers differ by only {m['rel_diff']:.1%} (< {th['min_rel_diff']:.1%}): too subtle")
        notes.append(f"printed copies differ by {m['rel_diff']:.1%}")
    elif ft == "label_geometry_mismatch":
        if m["gap_px"] < th["min_label_gap_px"] or m["gap_frac"] < th["min_label_gap_frac"]:
            out.append(f"label/bar gap is {m['gap_px']:.0f} px = {m['gap_frac']:.0%} of the axis "
                       f"(needs >= {th['min_label_gap_px']:g} px and {th['min_label_gap_frac']:.0%}): too subtle")
        notes.append(f"label/bar gap {m['gap_px']:.0f} px ({m['gap_frac']:.0%} of the axis)")
    elif ft == "legend_swap":
        if m["swatch_dist"] < th["min_swatch_dist"]:
            out.append(f"swapped colours differ by only {m['swatch_dist']:.0f} RGB units")
        notes.append(f"swapped colours differ by {m['swatch_dist']:.0f} RGB units")
    elif ft == "status_threshold_mismatch":
        dist = min((_img.dist(m["colour"], rgb) for st, rgb in M.STATUS_REF if st == m["rule_state"]), default=0.0)
        if dist < th["min_swatch_dist"]:
            out.append(f"light colour is only {dist:.0f} RGB units from the colour the rule asks for")
        notes.append(f"light {dist:.0f} RGB units away from the correct colour")
    return out


# --------------------------------------------------------------------------- 7. answer_format
def check_answer_format(c: Ctx) -> CheckResult:
    name, task, a, fault = "answer_format", c.task, c.task.answer, c.fault
    p: list[str] = []
    kind = a.kind
    if task.family == "probe" and not task.probe_type:
        p.append("probe task without probe_type")
    if task.family == "audit" and kind is not AnswerKind.AUDIT:
        p.append(f"audit task has answer kind {kind.value}")
    if task.family == "probe" and kind is AnswerKind.AUDIT:
        p.append("probe task has an audit answer")
    if not 1 <= task.difficulty <= 5:
        p.append(f"difficulty {task.difficulty} outside 1..5")
    bad_caps = [x for x in task.capabilities if x not in CAPABILITIES]
    if bad_caps:
        p.append(f"unknown capability tags {bad_caps}")
    if kind is AnswerKind.BOOL:
        if not isinstance(a.value, bool):
            p.append(f"BOOL answer is {a.value!r}")
    elif kind is AnswerKind.NUMBER:
        if isinstance(a.value, bool) or not isinstance(a.value, (int, float)) or not math.isfinite(float(a.value)):
            p.append(f"NUMBER answer {a.value!r} is not a finite number")
        if (a.tolerance_abs is None or a.tolerance_abs < 0 or not math.isfinite(a.tolerance_abs)) and \
                (a.tolerance_rel is None or a.tolerance_rel < 0):
            p.append("NUMBER answer has no valid tolerance")
    elif kind is AnswerKind.COUNT:
        if isinstance(a.value, bool) or not isinstance(a.value, int) or a.value < 0:
            p.append(f"COUNT answer {a.value!r} is not a non-negative integer")
    elif kind is AnswerKind.CHOICE:
        opts = a.options or []
        if len(opts) < 2:
            p.append("CHOICE answer has fewer than 2 options")
        if len(set(norm(o) for o in opts)) != len(opts):
            p.append("CHOICE options are not unique")
        if not isinstance(a.value, str) or a.value not in opts:
            p.append(f"CHOICE answer {a.value!r} is not one of the options")
    elif kind is AnswerKind.TEXT:
        if not isinstance(a.value, str) or not a.value.strip():
            p.append("TEXT answer is empty")
    elif kind is AnswerKind.AUDIT:
        truth = c.truth
        if truth is None:
            p.append("AUDIT answer value is not a valid AuditTruth")
        else:
            titles = [w.title for w in c.spec.widgets]
            if truth.consistent != (truth.fault_type is FaultType.NONE):
                p.append(f"consistent={truth.consistent} contradicts fault_type={truth.fault_type.value}")
            if truth.consistent:
                if truth.faulty_widget or truth.faulty_element:
                    p.append("a consistent dashboard must not name a faulty widget or element")
                if fault is not None and fault.fault_type is not FaultType.NONE:
                    p.append(f"answer says consistent but the fault record is {fault.fault_type.value}")
            else:
                if not truth.faulty_widget or truth.faulty_widget not in titles:
                    p.append(f"faulty_widget {truth.faulty_widget!r} is not a panel title of the spec")
                if fault is None or fault.fault_type is FaultType.NONE:
                    p.append("answer names a fault but the task has no fault record")
                else:
                    if truth.fault_type is not fault.fault_type:
                        p.append(f"answer fault_type {truth.fault_type.value} != fault record {fault.fault_type.value}")
                    if truth.faulty_widget != fault.widget_title:
                        p.append(f"answer widget {truth.faulty_widget!r} != fault record {fault.widget_title!r}")
                    if truth.faulty_element != fault.element:
                        p.append(f"answer element {truth.faulty_element!r} != fault record {fault.element!r}")
                    if task.variant not in ("base", "restyled"):
                        p.append(f"faulty answer on a '{task.variant}' task")
                    exp = FAULT_VISUAL_DEPENDENCE.get(fault.fault_type)
                    if exp and task.visual_dependence != exp:
                        p.append(f"visual_dependence {task.visual_dependence} != {exp} for {fault.fault_type.value}")
                    if not 0.0 <= fault.magnitude <= 1.0:
                        p.append(f"fault magnitude {fault.magnitude} outside 0..1")
                for al in truth.widget_aliases:
                    if al in titles:
                        p.append(f"alias {al!r} equals another panel title")
            if task.variant == "clean_twin" and not truth.consistent:
                p.append("clean_twin task whose answer is not 'consistent'")
    return _res(name, not p, "; ".join(p) or f"answer of kind {kind.value} is well-formed and consistent with the fault record")


# --------------------------------------------------------------------------- 8. blind_safety
_OPAQUE = re.compile(r"^[a-z][0-9a-f]{8,}$")


def blind_leaks(task: Task, extra_tokens: Optional[list[str]] = None) -> list[str]:
    """Leaks in what an evaluated model sees (``to_blind_item``). Empty list = safe."""
    item = to_blind_item(task)
    d = item.model_dump(mode="json")
    leaks: list[str] = []
    if set(d) != {"task_id", "image", "question", "answer_kind", "options"}:
        leaks.append(f"BlindItem exposes unexpected fields {sorted(d)}")
    q = item.question.replace(AUDIT_QUESTION, "")  # the shared audit prompt legitimately lists the fault names
    # options legitimately contain the answer (it is one of them), so they are scanned for hidden words only
    opts = " | ".join(item.options or [])
    ids = " ".join(v for k, v in (("task_id", item.task_id), ("image", item.image))
                   if _OPAQUE.match(Path(v).stem or ""))  # pre-opaque ids are covered by audit_blind_pack
    low_all = " ".join([q, opts, ids]).casefold()
    low_q = " ".join([q, ids]).casefold()
    for ft in FAULT_NAMES + ["clean_twin", "restyled", "clean twin"]:
        if ft.casefold() in low_all:
            leaks.append(f"text contains '{ft}'")
    if task.fault is not None and task.spec_id.casefold() in low_all:
        leaks.append("text contains the spec_id of a faulty variant")
    if re.search(r"-(?:" + "|".join(FAULT_NAMES) + r")\b|-restyle-|-nolabels", low_all):
        leaks.append("text contains a spec id suffix")
    # answer / meta strings
    for tok in _answer_tokens(task) + [t for t in (extra_tokens or []) if t]:
        if re.search(rf"(?<![\w]){re.escape(tok.casefold())}(?![\w])", low_q):
            leaks.append(f"text contains the answer or hidden metadata {tok!r}")
    for k, v in task.meta.items():
        if isinstance(v, str) and len(v) >= 6 and v.casefold() in low_all and k in ("orig_task_id", "clean_twin_spec_id",
                                                                                    "faulty_spec_id", "base_spec_id"):
            leaks.append(f"text contains meta[{k}]")
    return leaks


def _answer_tokens(task: Task) -> list[str]:
    a = task.answer
    toks: list[str] = []
    if a.kind in (AnswerKind.CHOICE, AnswerKind.TEXT) and isinstance(a.value, str) and len(a.value) >= 3:
        # a choice answer that is a quoted target of the question is not a leak (e.g. nothing to guess)
        quoted = {norm(x) for x in quoted_strings(task.question)}
        if norm(a.value) not in quoted:
            toks.append(a.value)
    elif a.kind is AnswerKind.NUMBER and isinstance(a.value, (int, float)):
        for dec in (0, 1, 2):
            s = f"{float(a.value):,.{dec}f}"
            if len(s.replace(",", "").replace(".", "")) >= 4:
                toks += [s, s.replace(",", "")]
    return list(dict.fromkeys(toks))


def check_blind_safety(c: Ctx) -> CheckResult:
    leaks = blind_leaks(c.task)
    return _res("blind_safety", not leaks, "; ".join(leaks) or "blind item shows only question, options and answer kind; "
                "no fault names, answer, metadata or variant words in them")


# --------------------------------------------------------------------------- 9. meta_consistency (warn)
def check_meta_consistency(c: Ctx) -> CheckResult:
    """Report disagreements between the renderer's geometry hints and what the pixels / text layer show.

    The hints (``meta.axes``, ``bars``, ``lights``, ``swatches``, ``end_label_colors``) are never used as
    answers by the re-derivation; any disagreement is reported here (severity ``warn``).
    """
    name, meta, arr, tl = "meta_consistency", c.meta, c.arr, c.tl
    if arr is None:
        return _res(name, False, _NO_IMAGE, "warn")
    out: list[str] = []
    for ax in meta.axes:
        if ax.horizontal:
            continue
        cal = M.calibrate_axis(tl, ax.widget_id)
        if cal is None:
            out.append(f"axis of {ax.widget_id}: not re-derivable from the tick labels")
            continue
        d0, d1 = abs(cal.row_of(ax.v_min) - ax.px_at_min), abs(cal.row_of(ax.v_max) - ax.px_at_max)
        if d0 > 1.5 or d1 > 2.5:
            out.append(f"axis of {ax.widget_id}: tick-label calibration differs from meta.axes by {max(d0, d1):.1f} px")
    for wid in {b.widget_id for b in meta.bars}:
        bm = M.measure_bar_chart(arr, tl, wid)
        if bm is None or bm.problems:
            continue
        by = {norm(b.category): b for b in bm.bars}
        for mb in (b for b in meta.bars if b.widget_id == wid):
            b = by.get(norm(mb.category))
            if b is not None and abs(b.value - mb.drawn_value) * bm.axis.px_per_unit > 1.5:
                out.append(f"bar {mb.category!r}: meta drawn_value {mb.drawn_value:g}, pixels {b.value:.0f}")
    for lb in meta.lights:
        st, _d = M.status_state(M.light_colour(arr, lb.bbox))
        if st != lb.drawn_state:
            out.append(f"light {lb.item!r}: meta {lb.drawn_state}, pixels {st}")
    for sw in meta.swatches:
        if _img.dist(M.swatch_colour(arr, sw.bbox), sw.color_rgb) > 12:
            out.append(f"swatch {sw.name!r}: meta colour differs from the pixels")
    for ec in meta.end_label_colors:
        ink, _bg, cov = _img.ink_colour(arr, ec.bbox)
        if cov > 0 and _img.dist(ink, ec.color_rgb) > 30:
            out.append(f"end label {ec.name!r}: meta colour {ec.color_rgb}, pixels {ink}")
    return _res(name, not out, "; ".join(out[:5]) or "meta axes, bars, lights, swatches and end-label colours match the pixels",
                "warn")


# --------------------------------------------------------------------------- 10. visual_dependence (warn)
def _text_vectors(c: Ctx, exclude: Optional[str]) -> list[list[float]]:
    """Numeric vectors printed in the text layer outside widget ``exclude``: table rows / columns, bar labels."""
    from ._text import table_view

    vecs: list[list[float]] = []
    tl = c.tl
    for wid in tl.widget_ids():
        if wid == exclude:
            continue
        tv = table_view(tl, wid)
        if tv is not None:
            grid = {(r, k): tv.value(r, k) for r in range(len(tv.rows)) for k in range(len(tv.headers))}
            for r in range(len(tv.rows)):
                vecs.append([v for k in range(len(tv.headers)) if (v := grid.get((r, k))) is not None])
            for k in range(len(tv.headers)):
                vecs.append([v for r in range(len(tv.rows)) if (v := grid.get((r, k))) is not None])
        labs = [parse_num(i.text) for i in sorted(tl.of(wid, "bar_label"), key=lambda i: i.bbox[0])]
        if labs:
            vecs.append([v for v in labs if v is not None])
    return vecs


def _leaks_via_text(c: Ctx, wid: str, values: list[float], tol: float) -> bool:
    need = max(2, math.ceil(0.75 * len(values)))  # a real leak prints (almost) every value
    for vec in _text_vectors(c, wid):
        hit = sum(1 for v in values if any(abs(v - x) <= tol for x in vec))
        if hit >= need:
            return True
    return False


def check_visual_dependence(c: Ctx) -> CheckResult:
    """Independent test of the ``visual_dependence`` label (requirement (a)): does a text-only reader get the answer?

    * label ``visual`` + audit: no text-layer clue may reveal the defect (status / legend defects have none; a
      changed bar *label* is a clue when the printed labels stop summing to the chart's annotation total);
    * label ``visual`` + probe: the measured chart values must not be printed elsewhere (a table row/column or
      other bar labels holding half of them lets a text-only solver answer).
    Severity ``warn``: a failing task is still correct, but its label overstates how visual it is.
    """
    name, task, tl = "visual_dependence", c.task, c.tl
    if task.visual_dependence != "visual":
        return _res(name, True, f"label '{task.visual_dependence}': nothing to confirm", "warn")
    if c.arr is None:
        return _res(name, False, _NO_IMAGE, "warn")
    if task.family == "audit":
        truth = c.truth
        if truth is None or truth.fault_type is not FaultType.LABEL_GEOMETRY_MISMATCH:
            return _res(name, True, "defect is only visible in colours / geometry: no text-layer clue exists", "warn")
        for wid in tl.widget_ids():
            if norm(tl.title(wid)) != norm(truth.faulty_widget or ""):
                continue
            labs = [parse_num(i.text) for i in tl.of(wid, "bar_label")]
            ann = [A.annotation_number(i) for i in tl.of(wid, "annotation")]
            if labs and ann and ann[0] is not None and None not in labs:
                if abs(sum(labs) - ann[0]) > 0.005 * max(abs(ann[0]), 1.0):
                    return _res(name, False, f"printed bar labels sum to {sum(labs):,.0f} but the annotation says "
                                f"{ann[0]:,.0f}: a text-only reader can notice the defect", "warn")
        return _res(name, True, "bar labels are consistent with all printed totals: only the bar height reveals the defect",
                    "warn")
    d = c.derived
    wid = d.widget_id
    if wid is None:
        return _res(name, True, "probe widget not identified (see evidence_sufficiency)", "warn")
    vals: list[float] = []
    bm = M.measure_bar_chart(c.arr, tl, wid)
    if bm is not None:
        tol = 0.75 / max(bm.axis.px_per_unit, 1e-9)  # printed numbers equal the measured ones to within pixel noise
        vals = [b.value for b in bm.bars]
    else:
        lm = M.measure_line_chart(c.arr, tl, wid)
        if lm is not None:
            tol = 0.75 / max(lm.axis.px_per_unit, 1e-9)
            vals = [p.value for pts in lm.points.values() for p in pts if p is not None]
    if not vals:
        return _res(name, True, "colour / status probe: no printed numbers can reveal it", "warn")
    if _leaks_via_text(c, wid, vals, tol):
        return _res(name, False, "the chart's values are printed in another panel, so a text-only reader can answer", "warn")
    return _res(name, True, "chart values are not printed anywhere in the text layer", "warn")


# --------------------------------------------------------------------------- driver
CHECKS: list[tuple[str, Callable[[Ctx], CheckResult]]] = [
    ("spec_valid", check_spec_valid),
    ("image_integrity", check_image_integrity),
    ("layout_legibility", check_layout),
    ("text_layer_rederivation", check_text_rederivation),
    ("pixel_rederivation", check_pixel_rederivation),
    ("evidence_sufficiency", check_evidence),
    ("answer_format", check_answer_format),
    ("blind_safety", check_blind_safety),
    ("meta_consistency", check_meta_consistency),
    ("visual_dependence", check_visual_dependence),
]


def validate_task(task: Task, spec: DashboardSpec, meta: RenderMeta, image_path: str | Path,
                  fault: Optional[FaultRecord] = None) -> ValidationReport:
    """Validate one task independently of the model under test. Deterministic; never raises.

    Each check is isolated: an exception becomes a failed ``validator_crash`` check.
    """
    tid = str(getattr(task, "task_id", "unknown"))
    checks: list[CheckResult] = []
    try:
        ctx = Ctx(task, spec, meta, image_path, fault)
    except Exception as e:  # noqa: BLE001
        return ValidationReport(task_id=tid, passed=False,
                                checks=[_res("validator_crash", False, f"setup: {type(e).__name__}: {e}")])
    for name, fn in CHECKS:
        try:
            checks.append(fn(ctx))
        except Exception as e:  # noqa: BLE001
            tb = traceback.extract_tb(e.__traceback__)[-1]
            checks.append(_res("validator_crash", False,
                               f"{name}: {type(e).__name__}: {e} ({Path(tb.filename).name}:{tb.lineno})"))
    return ValidationReport(task_id=tid, passed=all(ch.passed for ch in checks if ch.severity == "error"),
                            checks=checks)
