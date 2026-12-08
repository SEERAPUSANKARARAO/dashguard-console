"""pandas tables for the demo app (and tests): the same numbers as the report, as DataFrames.

Mock runs are never included unless a caller passes them explicitly (``include_mock=True`` in the
functions that take runs from ``RunData``); the app labels them when it does.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

import pandas as pd

from dashguard.models import CAPABILITIES, Task
from dashguard.report.data import CONDITION_ORDER, RunData, RunEntry, truth_fault_type
from dashguard.report.describe import (
    FAULT_LABELS,
    PROBE_LABELS,
    capability_label,
    describe_answer,
    describe_evidence,
    fault_label,
    probe_label,
)

FAULT_ROWS = [k for k in FAULT_LABELS if k != "none"] + ["none"]


def runs_for(rd: RunData, include_mock: bool = False) -> list[RunEntry]:
    return list(rd.runs) + (list(rd.mock_runs) if include_mock else [])


def _pct(e: Optional[dict]) -> Optional[float]:
    if not e:
        return None
    v = e.get("accuracy", e.get("rate"))
    return None if v is None or not e.get("n") else float(v)


def leaderboard_df(runs: Iterable[RunEntry]) -> pd.DataFrame:
    rows = []
    for r in runs:
        det = r.get("detection", default={}) or {}
        rows.append({
            "run": r.label + (" [MOCK]" if r.is_mock else ""),
            "kind": r.kind,
            "provider": r.provider,
            "condition": r.condition,
            "tasks": r.get("n_scored", default=0),
            "overall": _pct(r.overall),
            "overall_ci_low": r.overall.get("ci_low"),
            "overall_ci_high": r.overall.get("ci_high"),
            "audit": _pct(r.get("by_family", "audit")),
            "probe": _pct(r.get("by_family", "probe")),
            "detection_macro_f1": det.get("macro_f1"),
            "clean_false_alarm_rate": (r.get("clean_false_positive_rate", default={}) or {}).get("rate"),
            "names_right_panel": _pct((r.get("localisation", default={}) or {}).get("given_detected")),
            "sensitivity": (r.get("relevant_change_sensitivity", default={}) or {}).get("rate"),
            "invariance": (r.get("irrelevant_change_invariance", default={}) or {}).get("rate"),
        })
    return pd.DataFrame(rows)


def accuracy_matrix(runs: list[RunEntry], key: str, row_keys: list[str], row_label) -> pd.DataFrame:
    """rows = categories, columns = runs, values = accuracy (NaN where the run has no task there)."""
    data = {}
    for r in runs:
        d = r.get(key, default={}) or {}
        data[r.label + (" [MOCK]" if r.is_mock else "")] = [
            (_pct(d.get(k)) if d.get(k) else None) for k in row_keys]
    df = pd.DataFrame(data, index=[row_label(k) for k in row_keys], dtype=float)
    return df.dropna(how="all")


def by_fault_matrix(runs): return accuracy_matrix(runs, "by_fault_type", FAULT_ROWS, fault_label)
def by_probe_matrix(runs): return accuracy_matrix(runs, "by_probe_type", list(PROBE_LABELS), probe_label)
def by_capability_matrix(runs): return accuracy_matrix(runs, "by_capability", list(CAPABILITIES), capability_label)


def condition_matrix(runs: list[RunEntry], key: str = "by_fault_type", rows: Optional[list[str]] = None,
                     label=fault_label) -> pd.DataFrame:
    """Per model: accuracy for each condition (image / text_layer / question_only) per category."""
    rows = rows or FAULT_ROWS
    ents: dict[str, dict[str, RunEntry]] = {}
    for r in runs:
        if not r.is_baseline:
            ents.setdefault(r.name, {})[r.condition] = r
    cols = {}
    for name, conds in sorted(ents.items()):
        for c in CONDITION_ORDER:
            if c in conds:
                d = conds[c].get(key, default={}) or {}
                cols[f"{name} | {c}"] = [(_pct(d.get(k)) if d.get(k) else None) for k in rows]
    return pd.DataFrame(cols, index=[label(k) for k in rows], dtype=float).dropna(how="all")


# --------------------------------------------------------------------------- #
# task browser
# --------------------------------------------------------------------------- #
def task_table(rd: RunData, tasks: Optional[list[Task]] = None) -> pd.DataFrame:
    rows = []
    for t in (tasks if tasks is not None else rd.tasks):
        rows.append({
            "task_id": t.task_id, "family": t.family, "fault_type": truth_fault_type(t) or "-",
            "probe_type": t.probe_type or "-", "variant": t.variant, "difficulty": t.difficulty,
            "domain": t.meta.get("domain", "?"), "theme": t.meta.get("theme", "?"),
            "evidence": t.visual_dependence,
        })
    return pd.DataFrame(rows)


def filter_tasks(tasks: list[Task], families: Iterable[str] = (), fault_types: Iterable[str] = (),
                 difficulties: Iterable[int] = (), domains: Iterable[str] = (), variants: Iterable[str] = (),
                 probe_types: Iterable[str] = ()) -> list[Task]:
    """Empty filter = no restriction on that axis."""
    fam, ft, dif, dom, var, pt = (set(x) for x in (families, fault_types, difficulties, domains, variants, probe_types))
    out = []
    for t in tasks:
        if fam and t.family not in fam:
            continue
        if ft and (truth_fault_type(t) or "-") not in ft:
            continue
        if dif and t.difficulty not in dif:
            continue
        if dom and str(t.meta.get("domain", "?")) not in dom:
            continue
        if var and t.variant not in var:
            continue
        if pt and (t.probe_type or "-") not in pt:
            continue
        out.append(t)
    return out


def reveal(rd: RunData, task: Task) -> dict[str, str]:
    """The hidden answer in plain English (use behind a 'reveal' toggle)."""
    spec = rd.spec_for(task)
    return {"answer": describe_answer(task, spec), "evidence": describe_evidence(task, spec)}


def validation_rows(rd: RunData, task: Task) -> list[dict[str, Any]]:
    rep = rd.validation_for(task)
    if rep is None:
        return []
    return [{"check": c.name, "passed": c.passed, "severity": c.severity, "detail": c.detail} for c in rep.checks]


def model_results_for(rd: RunData, task: Task, runs: list[RunEntry]) -> list[dict[str, Any]]:
    """Response, parsed answer and score of every given run for one task (one row per run)."""
    out = []
    for r in runs:
        resp = rd.run_responses(r).get(task.task_id)
        sc = rd.run_scores(r).get(task.task_id)
        out.append({
            "run": r.label, "is_mock": r.is_mock, "kind": r.kind,
            "raw_text": resp.raw_text if resp else None,
            "parsed": (sc.components if sc else None),
            "correct": sc.correct if sc else None,
            "score": sc.score if sc else None,
            "error_category": sc.error_category if sc else None,
            "error": resp.error if resp else None,
        })
    return out
