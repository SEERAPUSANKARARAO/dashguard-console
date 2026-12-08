"""Aggregate validation reports: per-check pass rates and breakdowns by fault type / family / probe type."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Iterable, Optional, Union

from dashguard.models import AuditTruth, Task, ValidationReport


def _task_keys(t: Task) -> dict[str, str]:
    """Grouping keys of a task (fault type is the *answer's* class for audits, the probe's fault source otherwise)."""
    if t.family == "audit":
        try:
            ft = AuditTruth.model_validate(t.answer.value).fault_type.value
        except Exception:  # noqa: BLE001
            ft = "invalid"
    else:
        ft = t.fault.fault_type.value if t.fault is not None else "none"
    return {"family": t.family, "fault_type": ft, "probe_type": t.probe_type or "-", "variant": t.variant}


def _bucket() -> dict:
    return {"n": 0, "passed": 0, "failed_checks": Counter()}


def summarize_reports(reports: Iterable[ValidationReport],
                      tasks: Optional[Union[Iterable[Task], dict[str, Task]]] = None) -> dict:
    """Pass rates for the final report.

    ``reports``: ``ValidationReport`` objects. ``tasks`` (optional, list or ``{task_id: Task}``) adds the breakdown by
    family / fault type / probe type / variant; a task is found by ``task_id`` or ``meta['orig_task_id']``.
    Returns ``{"n_tasks", "n_passed", "n_rejected", "pass_rate", "per_check": {name: {"n", "passed",
    "pass_rate", "severity"}}, "by_family", "by_fault_type", "by_probe_type", "by_variant", "failed_tasks"}``.
    """
    reports = list(reports)
    tmap: dict[str, Task] = {}
    if tasks is not None:
        for k, t in (tasks.items() if isinstance(tasks, dict) else ((x.task_id, x) for x in tasks)):
            tmap[k] = t
            if t.meta.get("orig_task_id"):
                tmap.setdefault(t.meta["orig_task_id"], t)
    per_check: dict[str, dict] = defaultdict(lambda: {"n": 0, "passed": 0, "severity": "error"})
    groups: dict[str, dict[str, dict]] = {k: defaultdict(_bucket) for k in ("family", "fault_type", "probe_type", "variant")}
    failed: list[dict] = []
    n_pass = 0
    for r in reports:
        n_pass += int(r.passed)
        for ch in r.checks:
            pc = per_check[ch.name]
            pc["n"] += 1
            pc["passed"] += int(ch.passed)
            pc["severity"] = ch.severity
        bad = [ch.name for ch in r.checks if not ch.passed and ch.severity == "error"]
        if bad and len(failed) < 25:
            failed.append({"task_id": r.task_id, "failed": bad})
        t = tmap.get(r.task_id)
        if t is not None:
            for gname, key in _task_keys(t).items():
                b = groups[gname][key]
                b["n"] += 1
                b["passed"] += int(r.passed)
                b["failed_checks"].update(bad)
    n = len(reports)
    out = {
        "n_tasks": n,
        "n_passed": n_pass,
        "n_rejected": n - n_pass,
        "pass_rate": (n_pass / n) if n else 0.0,
        "per_check": {k: {**v, "pass_rate": v["passed"] / v["n"]} for k, v in sorted(per_check.items())},
        "failed_tasks": failed,
    }
    for gname, g in groups.items():
        out[f"by_{gname}"] = {k: {"n": b["n"], "passed": b["passed"], "pass_rate": b["passed"] / b["n"] if b["n"] else 0.0,
                                  "failed_checks": dict(b["failed_checks"])} for k, b in sorted(g.items())}
    return out
