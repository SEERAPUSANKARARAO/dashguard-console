"""Aggregate metrics over scored responses.

``compute_metrics(tasks, scores)`` groups scores by ``(provider, model_id, condition, is_mock)``
and returns::

    {"schema": "dashguard.metrics/1",
     "runs":      [run, ...],   # real models (kind="model") and baselines (kind="baseline")
     "mock_runs": [run, ...],   # synthetic responders, kept apart on purpose (kind="mock")
     "n_tasks": int, "notice": str}

Mock results are never merged with, or listed next to, real results. Each ``run`` has ``key``,
``label`` (mock labels end in "[MOCK]"), ``kind``, ``is_mock``, ``banner`` and the metric blocks.

Definitions (all counts are over *scored responses*; a response without a usable answer is wrong)
-----------------------------------------------------------------------------------------------
accuracy entry   ``{n, correct, accuracy, ci_low, ci_high, mean_score}``; Wilson 95% interval.
detection        audit tasks, positive class = faulty. Decision correct <=> ``components.detection``;
                 an unanswered audit counts as the wrong decision (FN on faulty, FP on clean).
                 precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = 2TP/(2TP+FP+FN); the same for the
                 'consistent' class; macro-F1 = mean F1 over classes with support > 0.
localisation     among faulty audits the model flagged as faulty: share whose widget matches.
classification   faulty audits only: predicted fault type (missed/unanswered = "none") against the
                 true type; macro-F1 over the true classes with support > 0.
clean FPR        clean audits the model did not answer "consistent" to / clean audits.
sensitivity      per group with a faulty base audit AND its clean-twin audit: the pair is sensitive
                 iff the model flags the base as faulty AND answers "consistent" on the twin.
                 Rate = sensitive pairs / pairs. An unanswered member makes the pair not sensitive.
invariance       per group with a restyled audit AND its base audit (same faulty content, other
                 theme/fonts): invariant iff (consistent, fault_type, normalised widget) are equal.
                 Both must be answered; otherwise the pair is not invariant (and is counted in
                 ``n_unanswered_pairs``). Correctness is not required: this measures stability.
parse failures   answered == False and no API error, over all scored responses.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable, Optional

from dashguard.eval.parsing import norm_text
from dashguard.models import AuditTruth, Task, TaskScore

SCHEMA = "dashguard.metrics/1"
Z95 = 1.959963984540054
MOCK_BANNER = "MOCK RUN: synthetic responder for pipeline testing. NOT a model result."
NOTICE = (
    "Mock runs are listed under 'mock_runs' and must never be merged with 'runs'. "
    "Baselines (kind='baseline') are deterministic no-model reference rows."
)


# --------------------------------------------------------------------------- #
# Statistics helpers
# --------------------------------------------------------------------------- #
def wilson_interval(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (``(0, 1)`` when n == 0)."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, centre - half)  # exact bounds at the extremes
    hi = 1.0 if k == n else min(1.0, centre + half)
    return lo, hi


def rate_entry(k: int, n: int) -> dict[str, Any]:
    if n <= 0:
        return {"n": 0, "k": 0, "rate": None, "ci_low": None, "ci_high": None}
    lo, hi = wilson_interval(k, n)
    return {"n": n, "k": k, "rate": k / n, "ci_low": lo, "ci_high": hi}


def _acc_entry(rows: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    n = len(rows)
    k = sum(s.correct for _, s in rows)
    lo, hi = wilson_interval(k, n)
    return {
        "n": n, "correct": k, "accuracy": (k / n) if n else None,
        "ci_low": lo if n else None, "ci_high": hi if n else None,
        "mean_score": (sum(s.score for _, s in rows) / n) if n else None,
    }


def _f1(tp: int, fp: int, fn: int) -> Optional[float]:
    d = 2 * tp + fp + fn
    return (2 * tp / d) if d else None


def _prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    return {
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": _f1(tp, fp, fn),
        "support": tp + fn,
    }


def _macro(values: Iterable[tuple[Optional[float], int]]) -> Optional[float]:
    """Mean of F1 over classes with support > 0 (an undefined F1 with support counts as 0)."""
    vals = [(f if f is not None else 0.0) for f, support in values if support > 0]
    return sum(vals) / len(vals) if vals else None


def _group(rows: list[tuple[Task, TaskScore]], keyfn: Callable[[Task], Any]) -> dict[str, dict]:
    buckets: dict[str, list[tuple[Task, TaskScore]]] = defaultdict(list)
    for task, score in rows:
        keys = keyfn(task)
        if keys is None:
            continue
        for k in keys if isinstance(keys, (list, tuple, set)) else [keys]:
            buckets[str(k)].append((task, score))
    return {k: _acc_entry(v) for k, v in sorted(buckets.items())}


# --------------------------------------------------------------------------- #
# Audit-specific blocks
# --------------------------------------------------------------------------- #
def _truth(task: Task) -> AuditTruth:
    return AuditTruth.model_validate(task.answer.value)


def _detection(audit: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    tp = fp = fn = tn = 0
    for task, s in audit:
        truth_consistent = _truth(task).consistent
        ok = bool(s.components.get("detection"))
        if not truth_consistent:
            tp, fn = tp + ok, fn + (not ok)
        else:
            tn, fp = tn + ok, fp + (not ok)
    faulty = _prf(tp, fp, fn)
    consistent = _prf(tn, fn, fp)
    n = tp + fp + fn + tn
    return {
        "n": n, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "accuracy": (tp + tn) / n if n else None,
        "faulty": faulty, "consistent": consistent,
        "macro_f1": _macro([(faulty["f1"], faulty["support"]), (consistent["f1"], consistent["support"])]),
    }


def _localisation(audit: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    faulty = [(t, s) for t, s in audit
              if not _truth(t).consistent and s.components.get("widget") is not None]
    detected = [(t, s) for t, s in faulty if s.components.get("detection")]
    return {
        "definition": "widget matches, among faulty audits the model flagged as faulty",
        "given_detected": rate_entry(sum(bool(s.components["widget"]) for _, s in detected), len(detected)),
        "of_all_faulty": rate_entry(sum(bool(s.components["widget"]) for _, s in faulty), len(faulty)),
    }


def _classification(audit: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    faulty = [(t, s) for t, s in audit if not _truth(t).consistent]
    truths, preds = [], []
    for t, s in faulty:
        c = s.components
        truths.append(_truth(t).fault_type.value)
        if c.get("answered") and c.get("pred_consistent") is False:
            preds.append(c.get("pred_fault_type") or "unspecified")
        else:
            preds.append("none")
    classes = sorted(set(truths))
    per_class = {}
    for cls in classes:
        tp = sum(t == cls and p == cls for t, p in zip(truths, preds))
        fp = sum(t != cls and p == cls for t, p in zip(truths, preds))
        fn = sum(t == cls and p != cls for t, p in zip(truths, preds))
        per_class[cls] = _prf(tp, fp, fn)
    confusion: dict[str, dict[str, int]] = {}
    for t, p in zip(truths, preds):
        confusion.setdefault(t, {})
        confusion[t][p] = confusion[t].get(p, 0) + 1
    return {
        "n": len(faulty),
        "accuracy": rate_entry(sum(t == p for t, p in zip(truths, preds)), len(faulty)),
        "macro_f1": _macro([(m["f1"], m["support"]) for m in per_class.values()]),
        "per_class": per_class,
        "confusion": confusion,
    }


def _pred_signature(score: TaskScore) -> Optional[tuple]:
    c = score.components
    if not c.get("answered") or c.get("pred_consistent") is None:
        return None
    if c["pred_consistent"]:
        return (True, "none", None)
    return (False, c.get("pred_fault_type"), norm_text(c.get("pred_widget")) or None)


def _pairs(audit: list[tuple[Task, TaskScore]], left: str, right: str):
    """Yield (group_id, left_row, right_row) for groups holding audit tasks of both variants."""
    by_group: dict[str, dict[str, tuple[Task, TaskScore]]] = defaultdict(dict)
    for task, s in sorted(audit, key=lambda r: r[0].task_id):
        by_group[task.group_id].setdefault(task.variant, (task, s))
    for gid in sorted(by_group):
        v = by_group[gid]
        if left in v and right in v:
            yield gid, v[left], v[right]


def _sensitivity(audit: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    n = k = base_flag = twin_alarm = both_correct = unanswered = 0
    by_ft: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for _, (bt, bs), (_tt, ts) in _pairs(audit, "base", "clean_twin"):
        if _truth(bt).consistent:
            continue  # a clean "base" has no faulty member to be sensitive to
        n += 1
        b_flag = bs.components.get("pred_consistent") is False
        t_clean = ts.components.get("pred_consistent") is True
        sensitive = b_flag and t_clean
        k += sensitive
        base_flag += b_flag
        twin_alarm += ts.components.get("pred_consistent") is False
        both_correct += bs.correct and ts.correct
        unanswered += (not bs.components.get("answered")) or (not ts.components.get("answered"))
        slot = by_ft[_truth(bt).fault_type.value]
        slot[0] += 1
        slot[1] += sensitive
    return {
        "definition": ("pair (faulty base, clean twin) is sensitive iff the base is flagged faulty "
                       "AND the twin is answered 'consistent'"),
        **rate_entry(k, n),
        "n_pairs": n, "n_sensitive": k,
        "base_flag_rate": rate_entry(base_flag, n),
        "twin_false_alarm_rate": rate_entry(twin_alarm, n),
        "both_correct": rate_entry(both_correct, n),
        "n_unanswered_pairs": unanswered,
        "by_fault_type": {ft: rate_entry(v[1], v[0]) for ft, v in sorted(by_ft.items())},
    }


def _invariance(audit: list[tuple[Task, TaskScore]]) -> dict[str, Any]:
    n = k = unanswered = same_correct = 0
    by_ft: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for _, (bt, bs), (_rt, rs) in _pairs(audit, "base", "restyled"):
        n += 1
        sb, sr = _pred_signature(bs), _pred_signature(rs)
        inv = sb is not None and sr is not None and sb == sr
        k += inv
        unanswered += sb is None or sr is None
        same_correct += bs.correct == rs.correct
        slot = by_ft[_truth(bt).fault_type.value]
        slot[0] += 1
        slot[1] += inv
    return {
        "definition": ("pair (base, restyled twin) is invariant iff (consistent, fault_type, "
                       "normalised faulty_widget) are identical; both must be answered"),
        **rate_entry(k, n),
        "n_pairs": n, "n_invariant": k,
        "correctness_agreement": rate_entry(same_correct, n),
        "n_unanswered_pairs": unanswered,
        "by_fault_type": {ft: rate_entry(v[1], v[0]) for ft, v in sorted(by_ft.items())},
    }


# --------------------------------------------------------------------------- #
# One run
# --------------------------------------------------------------------------- #
def run_kind(provider: str, is_mock: bool) -> str:
    if is_mock:
        return "mock"
    return "baseline" if provider.startswith("baseline:") else "model"


def compute_run_metrics(tasks: list[Task], scores: list[TaskScore]) -> dict[str, Any]:
    """Metrics for ONE (provider, model_id, condition, is_mock) run. Raises on mixed input."""
    keys = {(s.provider, s.model_id, s.condition, s.is_mock) for s in scores}
    if len(keys) != 1:
        raise ValueError(f"compute_run_metrics needs scores of exactly one run, got {sorted(keys)}")
    provider, model_id, condition, is_mock = next(iter(keys))
    by_id = {t.task_id: t for t in tasks}
    latest: dict[str, TaskScore] = {s.task_id: s for s in scores}  # last wins
    rows = [(by_id[tid], s) for tid, s in latest.items() if tid in by_id]
    audit = [(t, s) for t, s in rows if t.family == "audit"]
    probe = [(t, s) for t, s in rows if t.family == "probe"]
    n = len(rows)

    parse_fail = sum((not s.components.get("answered", False)) and not s.components.get("api_error", False)
                     for _, s in rows)
    api_err = sum(bool(s.components.get("api_error")) for _, s in rows)
    cats = Counter(s.error_category for _, s in rows if not s.correct and s.error_category)
    clean = [(t, s) for t, s in audit if _truth(t).consistent]
    clean_fp = sum(not s.components.get("detection") for _, s in clean)

    def ft_key(t: Task) -> Optional[str]:
        return _truth(t).fault_type.value if t.family == "audit" else None

    return {
        "key": {"provider": provider, "model_id": model_id, "condition": condition, "is_mock": is_mock},
        "label": f"{provider}/{model_id}/{condition}" + (" [MOCK]" if is_mock else ""),
        "kind": run_kind(provider, is_mock),
        "is_mock": is_mock,
        "banner": MOCK_BANNER if is_mock else None,
        "n_scored": n,
        "n_tasks_in_dataset": len(tasks),
        "coverage": rate_entry(n, len(tasks)),
        "overall": _acc_entry(rows),
        "by_family": _group(rows, lambda t: t.family),
        "by_variant": _group(rows, lambda t: t.variant),
        "by_fault_type": _group(audit, ft_key),
        "by_probe_type": _group(probe, lambda t: t.probe_type),
        "by_capability": _group(rows, lambda t: t.capabilities or None),
        "by_difficulty": _group(rows, lambda t: t.difficulty),
        "by_visual_dependence": _group(rows, lambda t: t.visual_dependence),
        "audit_by_visual_dependence": _group(audit, lambda t: t.visual_dependence),
        "by_domain": _group(rows, lambda t: t.meta.get("domain")),
        "by_theme": _group(rows, lambda t: t.meta.get("theme")),
        "detection": _detection(audit),
        "localisation": _localisation(audit),
        "classification": _classification(audit),
        "clean_false_positive_rate": {
            "definition": "clean audits not answered 'consistent' / clean audits",
            **rate_entry(clean_fp, len(clean)),
        },
        "relevant_change_sensitivity": _sensitivity(audit),
        "irrelevant_change_invariance": _invariance(audit),
        "parse_failure_rate": rate_entry(parse_fail, n),
        "api_error_rate": rate_entry(api_err, n),
        "error_categories": dict(sorted(cats.items())),
        "wrong_element_on_correct": sum(
            s.correct and s.error_category == "wrong_element" for _, s in rows
        ),
    }


def compute_metrics(tasks: list[Task], scores: list[TaskScore]) -> dict[str, Any]:
    """Metrics per (provider, model_id, condition, is_mock); mock runs kept in ``mock_runs``."""
    groups: dict[tuple, list[TaskScore]] = defaultdict(list)
    for s in scores:
        groups[(s.provider, s.model_id, s.condition, s.is_mock)].append(s)
    runs, mock_runs = [], []
    for key in sorted(groups, key=lambda k: (k[0], k[1], k[2], k[3])):
        run = compute_run_metrics(tasks, groups[key])
        (mock_runs if key[3] else runs).append(run)
    return {"schema": SCHEMA, "runs": runs, "mock_runs": mock_runs,
            "n_tasks": len(tasks), "notice": NOTICE}
