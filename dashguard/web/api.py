"""JSON payloads for the DashGuard Console (pure functions, no web framework).

Everything here is computed by ``dashguard.report`` (the same loader, definitions and wording as the static
report and the Streamlit demo), so a number on screen is the number in the report.

Answer-key discipline: nothing that reveals a task's reference answer (fault type, clean/faulty variant,
expected answer, evidence, model correctness) is returned unless the caller asks for it explicitly
(``spoilers=True`` for lists, ``reveal=True`` for one task).
"""
from __future__ import annotations

import io
import re
import threading
from pathlib import Path
from typing import Any, Iterable, Optional

from dashguard.models import AUDIT_QUESTION, Task
from dashguard.report import tables as T
from dashguard.report.build import Builder
from dashguard.report.data import (
    RunData,
    RunEntry,
    dataset_counts,
    load_run,
    review_summary,
    sort_runs,
    truth_fault_type,
    validation_check_stats,
)
from dashguard.report.describe import capability_label, fault_label, probe_label
from dashguard.report.findings import generate_findings

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
CONDITIONS = ("image", "text_layer", "question_only")
CONDITION_LABELS = {"image": "Image", "text_layer": "Text layer only", "question_only": "Question only"}
MAX_PAGE = 100


class NotFound(KeyError):
    """Unknown run, task or file (maps to HTTP 404)."""


class BadRequest(ValueError):
    """Invalid query (maps to HTTP 400)."""


# --------------------------------------------------------------------------- #
# workspace: finds run directories and caches their loaded data
# --------------------------------------------------------------------------- #
def _signature(run_dir: Path) -> float:
    files = [run_dir / "dataset" / "tasks.jsonl", run_dir / "validation_mutation.json", run_dir / "repro.json"]
    files += list(run_dir.glob("results/*/metrics.json")) + list(run_dir.glob("results/*/responses.jsonl"))
    mt = []
    for f in files:
        try:
            mt.append(f.stat().st_mtime)
        except OSError:
            pass
    return max(mt, default=0.0)


class Workspace:
    """A ``runs/`` folder. Read-only: nothing here writes to disk."""

    def __init__(self, root: Any):
        self.root = Path(root).resolve()
        self._cache: dict[str, tuple[float, RunData]] = {}
        self._lock = threading.Lock()

    def run_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir()
                      if RUN_ID_RE.match(p.name) and (p / "dataset" / "tasks.jsonl").is_file())

    def run_dir(self, run_id: str) -> Path:
        if not RUN_ID_RE.match(run_id or ""):
            raise NotFound(run_id)
        p = (self.root / run_id).resolve()
        if p.parent != self.root or not (p / "dataset" / "tasks.jsonl").is_file():
            raise NotFound(run_id)
        return p

    def get(self, run_id: str) -> RunData:
        p = self.run_dir(run_id)
        sig = _signature(p)
        with self._lock:
            hit = self._cache.get(run_id)
            if hit and hit[0] == sig:
                return hit[1]
        rd = load_run(p)  # outside the lock: loading can take a moment
        with self._lock:
            self._cache[run_id] = (sig, rd)
        return rd


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _cell(e: Optional[dict]) -> Optional[dict]:
    """{rate, n, k, lo, hi} from a metrics entry (accuracy- or rate-style), or None when empty."""
    if not e or not e.get("n"):
        return None
    rate = e.get("accuracy", e.get("rate"))
    if rate is None:
        return None
    return {"rate": float(rate), "n": int(e["n"]), "k": e.get("correct"),
            "lo": e.get("ci_low"), "hi": e.get("ci_high")}


def _tier(rd: RunData) -> str:
    for t in rd.tasks[:5]:
        if (t.meta or {}).get("tier"):
            return str(t.meta["tier"])
    return str(((rd.manifest or {}).get("config") or {}).get("tier") or "standard")


def _seed(rd: RunData) -> Optional[int]:
    return ((rd.manifest or {}).get("config") or {}).get("seed")


def _question(t: Task) -> str:
    return AUDIT_QUESTION if t.family == "audit" else t.question


def _image_size(rd: RunData, t: Task) -> tuple[int, int]:
    meta = rd.meta_for(t)
    if meta is not None:
        return meta.width, meta.height
    return t.meta.get("width", 1600), t.meta.get("height", 1000)


def _models(rd: RunData, include_mock: bool) -> list[RunEntry]:
    return T.runs_for(rd, include_mock=include_mock)


# --------------------------------------------------------------------------- #
# runs
# --------------------------------------------------------------------------- #
def runs_payload(ws: Workspace) -> list[dict]:
    out = []
    for rid in ws.run_ids():
        rd = ws.get(rid)
        tier = _tier(rd)
        out.append({
            "id": rid,
            "label": {"standard": "Standard", "hard": "Hard"}.get(tier, tier.title()) if rid in ("full", "hard") else rid,
            "tier": tier,
            "seed": _seed(rd),
            "n_tasks": len(rd.tasks),
            "n_images": (rd.manifest or {}).get("n_unique_images"),
            "n_models": len({r.entity for r in rd.real_models() if r.condition == "image"}),
            "tasks_sha": ((rd.manifest or {}).get("tasks_sha256") or "")[:12],
            "has_mock": bool(rd.mock_runs),
        })
    # the two shipped datasets first, in a stable order
    order = {"full": 0, "hard": 1}
    return sorted(out, key=lambda r: (order.get(r["id"], 9), r["id"]))


# --------------------------------------------------------------------------- #
# overview
# --------------------------------------------------------------------------- #
def overview_payload(rd: RunData, include_mock: bool = False) -> dict:
    c = dataset_counts(rd.tasks)
    checklist = [{"name": it.name, "state": it.state, "detail": it.detail} for it in Builder(rd).checklist().items]
    runs = _models(rd, include_mock)
    img = [r for r in runs if r.condition == "image" and r.kind == "model"]
    ranked = sorted(img, key=lambda r: (-(r.acc if r.acc is not None else -1.0), r.label))
    baselines = [r for r in runs if r.is_baseline]
    best_base = max((r.acc for r in baselines if r.acc is not None), default=None)
    top = ranked[0].acc if ranked else None
    return {
        "counts": {"tasks": len(rd.tasks), "images": c["n_images"]["images"], "scenarios": c["n_groups"]["groups"],
                   "audit": len(rd.audits), "probe": len(rd.probes)},
        "balance": {
            "Fault family (audit tasks)": {fault_label(k): v for k, v in c["audit_fault"].items()},
            "Domain": c["domain"], "Theme": c["theme"],
            "Difficulty": {str(k): v for k, v in c["difficulty"].items()},
            "Task family": c["family"],
        },
        "checklist": checklist,
        "headline": {
            "models": [{"id": r.dirname, "name": r.name, "provider": r.provider, "overall": _cell(r.overall),
                        "n_scored": r.get("n_scored", default=0), "n_tasks": r.get("n_tasks_in_dataset")}
                       for r in ranked],
            "best_baseline": best_base,
            "ceiling": bool(top is not None and top >= 0.99),
        },
        "hero": _hero(rd),
        "notes": list(rd.notes),
    }


def _hero(rd: RunData) -> Optional[dict]:
    """A deterministic faulty audit specimen with a visual-only fault, for the landing page."""
    pref = ("label_geometry_mismatch", "legend_swap", "status_threshold_mismatch", "value_mismatch", "blank_panel")
    faulty = [t for t in rd.audits if (truth_fault_type(t) or "none") != "none"]
    if not faulty:
        return None
    for ft in pref:
        for t in faulty:
            if truth_fault_type(t) == ft:
                return {"task_id": t.task_id}
    return {"task_id": faulty[0].task_id}


# --------------------------------------------------------------------------- #
# specimens (tasks)
# --------------------------------------------------------------------------- #
def _facets(rd: RunData, spoilers: bool) -> dict:
    def count(values: Iterable[Any]) -> dict:
        out: dict[str, int] = {}
        for v in values:
            out[str(v)] = out.get(str(v), 0) + 1
        return dict(sorted(out.items()))

    f = {
        "family": count(t.family for t in rd.tasks),
        "difficulty": count(t.difficulty for t in rd.tasks),
        "domain": count(t.meta.get("domain", "?") for t in rd.tasks),
        "probe": {probe_label(k): v for k, v in count(t.probe_type for t in rd.probes if t.probe_type).items()},
    }
    f["probe_keys"] = {probe_label(k): k for k in count(t.probe_type for t in rd.probes if t.probe_type)}
    if spoilers:
        f["fault"] = {fault_label(k): v for k, v in count(truth_fault_type(t) or "none" for t in rd.audits).items()}
        f["fault_keys"] = {fault_label(k): k for k in count(truth_fault_type(t) or "none" for t in rd.audits)}
        f["variant"] = count(t.variant for t in rd.tasks)
    return f


def _card(t: Task, spoilers: bool) -> dict:
    d = {"id": t.task_id, "family": t.family, "difficulty": t.difficulty,
         "domain": str(t.meta.get("domain", "?")), "theme": str(t.meta.get("theme", "?"))}
    if t.family == "probe":
        d["probe"] = probe_label(t.probe_type)
    if spoilers or t.family == "probe":
        # For an audit the evidence class is fault-type information ("text" is exactly value_mismatch),
        # so it stays behind the reveal. A probe's evidence class says nothing about its answer.
        d["evidence"] = t.visual_dependence
    if spoilers:
        d["variant"] = t.variant
        if t.family == "audit":
            d["fault"] = fault_label(truth_fault_type(t) or "none")
    return d


def tasks_payload(rd: RunData, *, family=(), difficulty=(), domain=(), probe=(), fault=(), variant=(),
                  q: str = "", offset: int = 0, limit: int = 24, spoilers: bool = False) -> dict:
    if (fault or variant) and not spoilers:
        raise BadRequest("Filtering by fault type or variant reveals answers; pass spoilers=1.")
    limit = max(1, min(int(limit), MAX_PAGE))
    offset = max(0, int(offset))
    try:
        diffs = [int(x) for x in difficulty]
    except ValueError as e:
        raise BadRequest("difficulty must be integers") from e
    tasks = T.filter_tasks(rd.tasks, family, fault, diffs, domain, variant, probe)
    q = (q or "").strip().lower()
    if q:
        tasks = [t for t in tasks if q in t.task_id.lower()]
    page = tasks[offset:offset + limit]
    return {"total": len(tasks), "offset": offset, "limit": limit, "ids": [t.task_id for t in tasks],
            "items": [_card(t, spoilers) for t in page], "facets": _facets(rd, spoilers)}


def _task(rd: RunData, task_id: str) -> Task:
    t = rd.by_id.get(task_id)
    if t is None:
        raise NotFound(task_id)
    return t


def media_path(rd: RunData, task_id: str) -> Path:
    p = rd.image_path(_task(rd, task_id))
    if p is None:
        raise NotFound(task_id)
    return p


def make_thumbnail(path: Path, width: int = 520) -> bytes:
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        h = max(1, round(im.height * width / im.width))
        im = im.resize((width, h), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82, optimize=True)
        return buf.getvalue()


def task_payload(rd: RunData, task_id: str, *, reveal: bool = False, include_mock: bool = False) -> dict:
    t = _task(rd, task_id)
    ids = [x.task_id for x in rd.tasks]
    i = ids.index(task_id)
    w, h = _image_size(rd, t)
    out: dict[str, Any] = {
        "id": t.task_id, "family": t.family, "difficulty": t.difficulty,
        "probe": probe_label(t.probe_type) if t.probe_type else None,
        "domain": str(t.meta.get("domain", "?")), "theme": str(t.meta.get("theme", "?")),
        "question": _question(t), "answer_kind": t.answer.kind.value if hasattr(t.answer.kind, "value") else str(t.answer.kind),
        "options": t.answer.options,
        "image": {"width": w, "height": h},
        "index": i, "total": len(ids), "prev": ids[i - 1] if i > 0 else None,
        "next": ids[i + 1] if i + 1 < len(ids) else None,
        "revealed": bool(reveal),
    }
    if reveal or t.family == "probe":
        # Audit tasks: evidence class and capability tags are fault-type information, so they are only
        # served with the answer key (red-team finding E1/E2, AUDIT/07).
        out["evidence"] = t.visual_dependence
        out["capabilities"] = [capability_label(c) for c in t.capabilities]
    if not reveal:
        return out
    r = T.reveal(rd, t)
    out["answer"], out["evidence_text"] = r["answer"], r["evidence"]
    out["variant"] = t.variant
    out["fault"] = None
    out["boxes"] = []
    if t.fault is not None and (truth_fault_type(t) or "none") != "none":
        out["fault"] = {"type": fault_label(truth_fault_type(t)), "widget": t.fault.widget_title,
                        "element": t.fault.element}
        meta, spec = rd.meta_for(t), rd.spec_for(t)
        titles = {wd.id: wd.title for wd in spec.widgets} if spec else {}
        boxes = {b.widget_id: b.bbox for b in (meta.widgets if meta else [])}
        if t.fault.widget_id in boxes:
            out["boxes"].append({"role": "fault", "title": titles.get(t.fault.widget_id, t.fault.widget_title or ""),
                                 "bbox": list(boxes[t.fault.widget_id])})
        for wid in t.fault.evidence_widget_ids:
            if wid in boxes and wid != t.fault.widget_id:
                out["boxes"].append({"role": "evidence", "title": titles.get(wid, ""), "bbox": list(boxes[wid])})
    out["validation"] = T.validation_rows(rd, t)
    out["models"] = T.model_results_for(rd, t, _models(rd, include_mock))
    return out


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
def _run_row(r: RunEntry) -> dict:
    det = r.get("detection", default={}) or {}
    return {
        "id": r.dirname, "label": r.label, "name": r.name, "entity": r.entity, "provider": r.provider,
        "model_id": r.model_id, "condition": r.condition, "kind": r.kind, "mock": r.is_mock,
        "n_scored": r.get("n_scored", default=0), "n_tasks": r.get("n_tasks_in_dataset"),
        "overall": _cell(r.overall), "audit": _cell(r.get("by_family", "audit")),
        "probe": _cell(r.get("by_family", "probe")), "f1": det.get("macro_f1"),
        "false_alarm": _cell(r.get("clean_false_positive_rate")),
        "names_panel": _cell((r.get("localisation", default={}) or {}).get("given_detected")),
        "sensitivity": _cell(r.get("relevant_change_sensitivity")),
        "invariance": _cell(r.get("irrelevant_change_invariance")),
        "api_error": _cell(r.get("api_error_rate")),
    }


def _matrix(runs: list[RunEntry], key: str, row_keys: list[str], row_label) -> dict:
    rows = [k for k in row_keys if any((r.get(key, default={}) or {}).get(k) for r in runs)]
    return {
        "rows": [{"key": k, "label": row_label(k)} for k in rows],
        "cols": [{"id": r.dirname, "label": r.label, "baseline": r.is_baseline} for r in runs],
        "cells": {k: {r.dirname: _cell((r.get(key, default={}) or {}).get(k)) for r in runs} for k in rows},
    }


def models_payload(rd: RunData, include_mock: bool = False) -> dict:
    runs = sort_runs(_models(rd, include_mock))
    image_runs = [r for r in runs if r.condition == "image"]
    # one entry per model identity, with its three conditions side by side
    ents: dict[str, dict] = {}
    for r in runs:
        if r.is_baseline:
            continue
        e = ents.setdefault(r.entity, {"entity": r.entity, "name": r.name, "provider": r.provider, "mock": r.is_mock,
                                       "conditions": {}, "by_fault": {}})
        overall = _cell(r.overall)
        e["conditions"][r.condition] = dict(overall, n_scored=r.get("n_scored", default=0)) if overall else None
        for k in T.FAULT_ROWS:
            c = _cell((r.get("by_fault_type", default={}) or {}).get(k))
            if c:
                e["by_fault"].setdefault(k, {})[r.condition] = c
    return {
        "runs": [_run_row(r) for r in runs],
        "matrices": {
            "fault": _matrix(image_runs, "by_fault_type", T.FAULT_ROWS, fault_label),
            "probe": _matrix(image_runs, "by_probe_type", list(T.PROBE_LABELS), probe_label),
            "capability": _matrix(image_runs, "by_capability", list(T.CAPABILITIES), capability_label),
        },
        "conditions": {
            "order": list(CONDITIONS), "labels": CONDITION_LABELS,
            "fault_rows": [{"key": k, "label": fault_label(k)} for k in T.FAULT_ROWS],
            "entities": sorted(ents.values(), key=lambda e: e["name"]),
        },
        "findings": [{"group": f.group, "text": f.text} for f in generate_findings(rd)],
        "notes": list(rd.notes),
    }


# --------------------------------------------------------------------------- #
# proof
# --------------------------------------------------------------------------- #
def proof_payload(rd: RunData) -> dict:
    n_pass = sum(r.passed for r in rd.validation.values())
    mut = rd.mutation
    repro = rd.repro
    rs = review_summary(rd.review)
    rejected = (rd.rejected or {}).get("rejected") or []
    return {
        "validation": {
            "n_total": len(rd.validation), "n_pass": n_pass,
            "checks": validation_check_stats(rd.validation.values()) if rd.validation else [],
            "rejected": rejected,
        },
        "mutation": None if not mut else {
            "n_mutants": mut.get("n_mutants"), "n_caught": mut.get("n_caught"), "n_kinds": mut.get("n_kinds"),
            "catch_rate": mut.get("catch_rate"), "survivors": len(mut.get("survivors") or []),
            "by_kind": sorted(({"kind": k, "n": v.get("n"), "caught": v.get("caught")}
                               for k, v in (mut.get("by_mutation") or {}).items()), key=lambda x: x["kind"]),
        },
        "repro": None if not repro else {
            "identical": bool(repro.get("identical")), "image_hash_mismatches": repro.get("image_hash_mismatches"),
            "n_images": repro.get("n_images"), "seed": repro.get("seed"),
            "tasks_sha256": repro.get("tasks_sha256_a"),
        },
        "review": rs,
        "manifest": {"tasks_sha256": (rd.manifest or {}).get("tasks_sha256"), "seed": _seed(rd),
                     "tier": _tier(rd), "versions": (rd.manifest or {}).get("versions"),
                     "dashguard_version": (rd.manifest or {}).get("dashguard_version")},
        "integrity": [
            "Reference answers come from the generation spec; the validator re-measures bar heights, light colours and legend "
            "swatches from the PNG and compares the printed text with the renderer's own text record (not OCR), and never imports the truth code.",
            "No language model writes, checks or judges any answer. Scoring is deterministic Python.",
            "Evaluated models receive only the blind pack: opaque ids, shuffled order, image and question.",
            "Mock runs are plumbing checks and never appear in results.",
        ],
        "notes": list(rd.notes),
    }


# --------------------------------------------------------------------------- #
# exports
# --------------------------------------------------------------------------- #
def export_rows(rd: RunData, what: str, include_mock: bool = False, spoilers: bool = False) -> list[dict]:
    if what == "leaderboard":
        rows = []
        for r in _models(rd, include_mock):
            row = _run_row(r)
            rows.append({
                "model": r.name, "provider": r.provider, "condition": r.condition, "kind": r.kind,
                "tasks_scored": row["n_scored"], "tasks_in_dataset": row["n_tasks"],
                "accuracy": (row["overall"] or {}).get("rate"), "ci_low": (row["overall"] or {}).get("lo"),
                "ci_high": (row["overall"] or {}).get("hi"), "audit_accuracy": (row["audit"] or {}).get("rate"),
                "probe_accuracy": (row["probe"] or {}).get("rate"), "detection_macro_f1": row["f1"],
                "clean_false_alarm_rate": (row["false_alarm"] or {}).get("rate"),
            })
        return rows
    if what == "tasks":
        rows = []
        for t in rd.tasks:
            row = {"task_id": t.task_id, "family": t.family, "difficulty": t.difficulty,
                   "domain": t.meta.get("domain", "?"), "theme": t.meta.get("theme", "?")}
            if spoilers:
                row["evidence"] = t.visual_dependence
                row["variant"] = t.variant
                row["fault_type"] = truth_fault_type(t) or "-"
                row["probe_type"] = t.probe_type or "-"
            rows.append(row)
        return rows
    raise BadRequest("what must be 'leaderboard' or 'tasks'")
