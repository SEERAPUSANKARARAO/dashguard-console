"""Deterministic baselines that need no API and no model.

They answer through the normal provider interface so they flow through ``run_eval`` ->
``score_responses`` -> ``compute_metrics`` like any model, and appear as ``kind="baseline"`` rows
(provider names ``baseline:always_consistent`` etc.). They are real reference points, not mocks
(``is_mock=False``).

* ``always_consistent``            says "no defect" on every audit.
* ``always_faulty_majority_class`` says "faulty" with the most common fault class of the dataset
                                   (a label prior from ``tasks``; defaults to the first fault type).
* ``uniform_random(seed)``         fair coin for the consistent flag, uniform fault class.

On probes, the constant baselines return a trivial constant answer per answer kind (BOOL true,
COUNT 0, NUMBER 0, CHOICE first option, TEXT empty); the majority baseline uses the most frequent
reference answer per kind when ``tasks`` is given. None of them names a widget or element.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any, Iterable, Optional, Union

from dashguard.io import read_jsonl
from dashguard.eval.providers import (
    Provider,
    ProviderRequest,
    ProviderResult,
    _audit_json,
    _random_payload,
    _task_rng,
)
from dashguard.models import AnswerKind, AuditTruth, BlindItem, FaultType, Task

FAULT_CLASSES = [f.value for f in FaultType if f is not FaultType.NONE]
BASELINE_NAMES = ("always_consistent", "always_faulty_majority_class", "uniform_random")


def _constant_probe(item: BlindItem) -> dict:
    k = item.answer_kind
    if k == AnswerKind.BOOL:
        return {"answer": True}
    if k in (AnswerKind.NUMBER, AnswerKind.COUNT):
        return {"answer": 0}
    if k == AnswerKind.CHOICE and item.options:
        return {"answer": item.options[0]}
    return {"answer": ""}


class _Baseline(Provider):
    is_mock = False
    base_name = ""

    @property
    def name(self) -> str:  # type: ignore[override]
        return f"baseline:{self.base_name}"

    def _payload(self, item: BlindItem) -> dict:
        raise NotImplementedError

    def complete(self, request: ProviderRequest, model: str) -> ProviderResult:
        text = json.dumps(self._payload(request.item))
        return ProviderResult(text, 0, 0, 0.0, {"baseline": self.base_name})

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "baseline": self.base_name}


class AlwaysConsistent(_Baseline):
    base_name = "always_consistent"

    def _payload(self, item: BlindItem) -> dict:
        if item.answer_kind == AnswerKind.AUDIT:
            return _audit_json(True, "none", None, None)
        return _constant_probe(item)


class AlwaysFaultyMajorityClass(_Baseline):
    base_name = "always_faulty_majority_class"

    def __init__(self, tasks: Union[None, str, Path, Iterable[Task]] = None,
                 majority_class: Optional[str] = None, **_: Any):
        if isinstance(tasks, (str, Path)):
            tasks = list(read_jsonl(tasks, Task))
        tasks = list(tasks or [])
        self.majority_class = majority_class or self._majority_fault(tasks)
        if self.majority_class not in FAULT_CLASSES:
            raise ValueError(f"majority_class must be one of {FAULT_CLASSES}")
        self.probe_prior = self._probe_priors(tasks)

    @staticmethod
    def _majority_fault(tasks: list[Task]) -> str:
        counts: Counter = Counter()
        for t in tasks:
            if t.family == "audit":
                truth = AuditTruth.model_validate(t.answer.value)
                if not truth.consistent:
                    counts[truth.fault_type.value] += 1
        if not counts:
            return FAULT_CLASSES[0]
        best = max(counts.values())
        return next(c for c in FAULT_CLASSES if counts.get(c, 0) == best)  # deterministic tie-break

    @staticmethod
    def _probe_priors(tasks: list[Task]) -> dict[str, Any]:
        by_kind: dict[str, list[Any]] = {}
        for t in tasks:
            if t.family == "probe":
                by_kind.setdefault(t.answer.kind.value, []).append(t.answer.value)
        prior: dict[str, Any] = {}
        for kind, vals in by_kind.items():
            if kind == AnswerKind.NUMBER.value:
                prior[kind] = float(median(float(v) for v in vals))
            else:
                prior[kind] = Counter(str(v) if kind != AnswerKind.BOOL.value else bool(v)
                                      for v in vals).most_common(1)[0][0]
        return prior

    def _payload(self, item: BlindItem) -> dict:
        if item.answer_kind == AnswerKind.AUDIT:
            return _audit_json(False, self.majority_class, None, None)
        prior = self.probe_prior.get(item.answer_kind.value)
        if prior is None:
            return _constant_probe(item)
        if item.answer_kind == AnswerKind.COUNT:
            return {"answer": int(float(prior))}
        if item.answer_kind == AnswerKind.CHOICE:
            return {"answer": prior if prior in (item.options or []) else (item.options or [""])[0]}
        return {"answer": prior}

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "majority_class": self.majority_class}


class UniformRandom(_Baseline):
    base_name = "uniform_random"

    def __init__(self, seed: int = 0, **_: Any):
        self.seed = int(seed)

    def _payload(self, item: BlindItem) -> dict:
        rng = _task_rng(self.seed, item.task_id)
        return _random_payload(item, rng)

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "seed": self.seed}


def get_baseline(name: str, **kw: Any) -> Provider:
    if name == "always_consistent":
        return AlwaysConsistent()
    if name == "always_faulty_majority_class":
        return AlwaysFaultyMajorityClass(**kw)
    if name in ("uniform_random", "uniform_random(seed)"):
        return UniformRandom(**kw)
    raise ValueError(f"unknown baseline {name!r}; expected one of {BASELINE_NAMES}")
