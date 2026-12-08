"""Deterministic scoring of model responses against hidden reference answers.

No LLM judge, ever. Everything is string/number comparison against ``Task.answer``.

Audit tasks (``AnswerKind.AUDIT``)
    components  detection   predicted ``consistent`` flag equals the truth
                fault_class predicted fault type equals the truth (faulty tasks, detected)
                widget      predicted panel title matches the true title or an alias
                element     predicted element matches (only when the truth names an element)
    score       0.4*detection + 0.2*fault_class + 0.3*widget + 0.1*element over the components
                that apply (weights renormalised when there is no element); clean tasks: detection
    correct     detection AND (clean OR (fault_class AND widget))
Probe tasks: NUMBER within ``tolerance_abs`` or ``tolerance_rel`` (either suffices; exact within
1e-9 when neither is set), COUNT exact integer, CHOICE/TEXT normalised match against value or
``accepted``, BOOL equality. ``score`` is 1.0 or 0.0.

``error_category``: false_alarm, missed_fault, wrong_class, wrong_widget, wrong_element,
wrong_value, format_error, empty. ``wrong_element`` is set on a *correct* audit whose element is
wrong (partial credit); every other category marks an incorrect response. API failures with no
reply text count as ``empty``.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Optional, Union

from dashguard.eval.metrics import compute_metrics
from dashguard.eval.parsing import norm_text, normalise_payload, parse_answer, to_bool
from dashguard.io import dump_json, read_jsonl, write_jsonl
from dashguard.models import (
    AnswerKind,
    AuditTruth,
    BlindItem,
    FaultType,
    ModelResponse,
    Task,
    TaskScore,
    to_blind_item,
)

AUDIT_WEIGHTS = {"detection": 0.4, "fault_class": 0.2, "widget": 0.3, "element": 0.1}


# --------------------------------------------------------------------------- #
# String matching
# --------------------------------------------------------------------------- #
def name_matches(pred: Optional[str], truth: Optional[str]) -> bool:
    """Case/punctuation/whitespace/quote tolerant title match.

    Equal after normalisation, or the true name appears as a contiguous token run inside the
    prediction with only a few extra words (``the "Daily Output" panel``). The slack shrinks for
    short names so that a list of several panels cannot match by containing the right one."""
    p, t = norm_text(pred).split(), norm_text(truth).split()
    if not p or not t:
        return False
    if p == t:
        return True
    slack = min(3, max(1, len(t)))
    if len(p) - len(t) > slack:
        return False
    return any(p[i : i + len(t)] == t for i in range(len(p) - len(t) + 1))


def _keys(s: Any) -> set[str]:
    n = norm_text(s)
    return {n, n.replace(" ", "")}


def _blind_for_scoring(task: Task) -> BlindItem:
    """Blind view used only to parse: CHOICE options extended by accepted spellings."""
    item = to_blind_item(task)
    if item.options and task.answer.accepted:
        opts = list(item.options) + [a for a in task.answer.accepted if a not in item.options]
        item = item.model_copy(update={"options": opts})
    return item


def _payload(task: Task, resp: ModelResponse) -> Optional[dict]:
    item = _blind_for_scoring(task)
    if (resp.raw_text or "").strip():
        return parse_answer(resp.raw_text, item)
    if resp.parsed and resp.parse_ok:
        return normalise_payload(resp.parsed, item)
    return None


# --------------------------------------------------------------------------- #
# Audit
# --------------------------------------------------------------------------- #
def _accepted_elements(task: Task, truth: AuditTruth) -> list[str]:
    """Element names that count as naming the faulty element.

    Normally just ``truth.faulty_element``. A legend swap exchanges the colours of TWO series, so
    the picture shows no way to say which of the pair is "the" faulty one: both swapped names are
    accepted (the independent validator already treats the pair symmetrically). The pair comes
    from the hidden fault record; the evaluated model never sees it."""
    if not truth.faulty_element:
        return []
    names = [truth.faulty_element]
    if truth.fault_type == FaultType.LEGEND_SWAP and task.fault is not None:
        for n in task.fault.details.get("swapped_names") or []:
            if isinstance(n, str) and n not in names:
                names.append(n)
    return names


def _score_audit(task: Task, pred: dict) -> tuple[bool, float, dict, Optional[str]]:
    truth = AuditTruth.model_validate(task.answer.value)
    pred_consistent = bool(pred["consistent"])
    detection = pred_consistent == truth.consistent
    comp: dict[str, Any] = {
        "truth_consistent": truth.consistent, "truth_fault_type": truth.fault_type.value,
        "pred_consistent": pred_consistent, "pred_fault_type": pred.get("fault_type"),
        "pred_widget": pred.get("faulty_widget"), "pred_element": pred.get("faulty_element"),
        "detection": detection, "fault_class": None, "widget": None, "element": None,
        "element_applicable": False,
    }
    if truth.consistent:
        return detection, 1.0 if detection else 0.0, comp, (None if detection else "false_alarm")

    flagged = detection  # truth is faulty: detection means the model flagged it
    fault_class = flagged and pred.get("fault_type") == truth.fault_type.value
    names = [truth.faulty_widget, *truth.widget_aliases] if truth.faulty_widget else []
    widget = (flagged and any(name_matches(pred.get("faulty_widget"), n) for n in names)) if names else None
    element_applicable = bool(truth.faulty_element)
    element = flagged and element_applicable and any(
        name_matches(pred.get("faulty_element"), n) for n in _accepted_elements(task, truth))
    comp.update(fault_class=fault_class, widget=widget, element=element if element_applicable else None,
                element_applicable=element_applicable, widget_applicable=bool(names))

    weights = {"detection": detection, "fault_class": fault_class}
    if names:
        weights["widget"] = widget
    if element_applicable:
        weights["element"] = bool(element)
    total = sum(AUDIT_WEIGHTS[k] for k in weights)
    score = sum(AUDIT_WEIGHTS[k] for k, ok in weights.items() if ok) / total
    correct = detection and fault_class and (widget or not names)

    category = None
    if not detection:
        category = "missed_fault"
    elif not fault_class:
        category = "wrong_class"
    elif names and not widget:
        category = "wrong_widget"
    elif element_applicable and not element:
        category = "wrong_element"
    return correct, score, comp, category


# --------------------------------------------------------------------------- #
# Probe
# --------------------------------------------------------------------------- #
def _score_probe(task: Task, pred: dict) -> tuple[bool, float, dict, Optional[str]]:
    a = task.answer
    value = pred["answer"]
    comp: dict[str, Any] = {"answer_kind": a.kind.value, "pred": value, "truth": a.value}
    if a.kind == AnswerKind.NUMBER:
        truth = float(a.value)
        diff = abs(float(value) - truth)
        ok = math.isclose(float(value), truth, rel_tol=1e-9, abs_tol=1e-9)
        if a.tolerance_abs is not None:
            ok = ok or diff <= a.tolerance_abs
        if a.tolerance_rel is not None:
            ok = ok or diff <= a.tolerance_rel * abs(truth)
        comp.update(abs_error=diff, rel_error=(diff / abs(truth)) if truth else None)
    elif a.kind == AnswerKind.COUNT:
        ok = int(value) == int(round(float(a.value)))
    elif a.kind == AnswerKind.BOOL:
        ok = bool(value) == bool(to_bool(a.value) if isinstance(a.value, str) else a.value)
    else:  # CHOICE / TEXT
        accepted: set[str] = set()
        for s in [a.value, *a.accepted]:
            accepted |= _keys(s)
        ok = bool(_keys(value) & (accepted - {""}))
    comp["correct"] = ok
    return ok, 1.0 if ok else 0.0, comp, (None if ok else "wrong_value")


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def score_response(task: Task, resp: ModelResponse) -> TaskScore:
    """Score one response against its task (pure function)."""
    pred = _payload(task, resp)
    base = dict(task_id=task.task_id, provider=resp.provider, model_id=resp.model_id,
                condition=resp.condition, is_mock=resp.is_mock)
    has_text = bool((resp.raw_text or "").strip())
    api_error = resp.error is not None and not has_text
    if pred is None:
        category = "empty" if (not has_text and not (resp.parsed and resp.parse_ok)) else "format_error"
        comp = {"answered": False, "parse_ok": False, "api_error": api_error,
                "kind": "audit" if task.family == "audit" else "probe", "detection": False}
        if task.family == "audit":
            truth = AuditTruth.model_validate(task.answer.value)
            comp.update(truth_consistent=truth.consistent, truth_fault_type=truth.fault_type.value,
                        pred_consistent=None, pred_fault_type=None, pred_widget=None,
                        pred_element=None, fault_class=False if not truth.consistent else None,
                        widget=False if not truth.consistent else None)
        return TaskScore(correct=False, score=0.0, components=comp, error_category=category, **base)
    if task.answer.kind == AnswerKind.AUDIT:
        correct, score, comp, category = _score_audit(task, pred)
        comp["kind"] = "audit"
    else:
        correct, score, comp, category = _score_probe(task, pred)
        comp["kind"] = "probe"
    comp.update(answered=True, parse_ok=True, api_error=False)
    return TaskScore(correct=bool(correct), score=float(score), components=comp,
                     error_category=category, **base)


def load_responses(path: Union[str, Path]) -> list[ModelResponse]:
    """Read responses.jsonl; for a repeated (run, task) the LAST line wins (retries, resumes)."""
    last: dict[tuple, ModelResponse] = {}
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = ModelResponse.model_validate_json(line)
                last[(r.provider, r.model_id, r.condition, r.is_mock, r.task_id)] = r
    return list(last.values())


def score_responses(
    tasks_jsonl: Union[str, Path], responses_jsonl: Union[str, Path], out_dir: Union[str, Path]
) -> Path:
    """Score every response and write ``out_dir/scores.jsonl`` and ``out_dir/metrics.json``.

    ``responses_jsonl`` may hold several runs; they are scored and reported separately, keyed by
    (provider, model, condition, is_mock). Mock runs are listed under ``mock_runs`` only.
    Returns ``out_dir``."""
    out_dir = Path(out_dir)
    tasks = list(read_jsonl(tasks_jsonl, Task))
    by_id = {t.task_id: t for t in tasks}
    scores: list[TaskScore] = []
    unknown: list[str] = []
    for resp in load_responses(responses_jsonl):
        task = by_id.get(resp.task_id)
        if task is None:
            unknown.append(resp.task_id)
            continue
        scores.append(score_response(task, resp))
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "scores.jsonl", scores)
    metrics = compute_metrics(tasks, scores)
    if unknown:
        metrics["unknown_task_ids"] = sorted(set(unknown))
    dump_json(out_dir / "metrics.json", metrics)
    return out_dir
