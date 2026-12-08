"""Dataset-level helpers: load a built dataset, re-validate it, and scan its blind pack for leaks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from dashguard.models import AUDIT_QUESTION, BlindItem, DashboardSpec, FaultType, RenderMeta, Task, ValidationReport

from .checks import blind_leaks, validate_task

Item = tuple[Task, DashboardSpec, RenderMeta, Path]


def load_items(dataset_dir: str | Path) -> list[Item]:
    """``(Task, spec, meta, image_path)`` for every task of ``<dataset>/tasks.jsonl`` (as the pipeline writes it)."""
    ds = Path(dataset_dir)
    out: list[Item] = []
    for line in (ds / "tasks.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        t = Task.model_validate_json(line)
        spec = DashboardSpec.model_validate_json((ds / "specs" / f"{t.spec_id}.json").read_text(encoding="utf-8"))
        meta = RenderMeta.model_validate_json((ds / "render_meta" / f"{t.spec_id}.json").read_text(encoding="utf-8"))
        out.append((t, spec, meta, ds / t.image_path))
    return out


def validate_dataset(dataset_dir: str | Path, limit: Optional[int] = None) -> list[ValidationReport]:
    """Re-validate every task of a built dataset (sequential, deterministic)."""
    items = load_items(dataset_dir)
    return [validate_task(t, s, m, p, t.fault) for t, s, m, p in items[:limit]]


def audit_blind_pack(dataset_dir: str | Path) -> dict:
    """Scan ``<dataset>/blind`` (what evaluated models receive) for leaks of hidden information.

    Checks every ``BlindItem``: allowed fields only; the question (minus the shared audit prompt), the options,
    the opaque task id and image file name contain no fault names, spec ids, variant words, answers or task
    metadata; image file names are not derived from spec ids. Returns ``{"n_items", "n_leaks", "leaks": [...]}``.
    """
    ds = Path(dataset_dir)
    blind = ds / "blind"
    tasks = {t.task_id: t for t in (Task.model_validate_json(l) for l in
                                    (ds / "tasks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())}
    specs = {p.stem for p in (ds / "specs").glob("*.json")}
    leaks: list[str] = []
    n = 0
    for line in (blind / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        n += 1
        try:
            d = json.loads(line)
        except ValueError:
            leaks.append(f"line {n}: not valid JSON")
            continue
        if not isinstance(d, dict) or "task_id" not in d:
            leaks.append(f"line {n}: not a blind item")
            continue
        if set(d) != {"task_id", "image", "question", "answer_kind", "options"}:
            leaks.append(f"{d.get('task_id')}: unexpected fields {sorted(d)}")
        t = tasks.get(d["task_id"])
        if t is None:
            leaks.append(f"{d['task_id']}: not in tasks.jsonl")
            continue
        try:  # unknown / missing fields are already reported above; scan the rest of the item regardless
            item = BlindItem.model_validate({k: d[k] for k in ("task_id", "image", "question", "answer_kind", "options") if k in d})
        except Exception as e:  # noqa: BLE001
            leaks.append(f"{d.get('task_id')}: malformed blind item ({type(e).__name__})")
            continue
        stem = Path(item.image).stem
        if stem in specs or any(stem.startswith(s + "-") for s in specs):
            leaks.append(f"{item.task_id}: image name {item.image!r} reveals a spec id")
        if not (blind / item.image).is_file():
            leaks.append(f"{item.task_id}: image file {item.image!r} missing from the blind pack")
        if item.question != t.question or (item.options or None) != (t.answer.options or None):
            leaks.append(f"{item.task_id}: blind question / options differ from tasks.jsonl")
        # scan what the file really contains (a doctored blind pack is the thing to catch), not what the task would give
        shown = t.model_copy(update={"image_path": item.image, "question": item.question, "task_id": item.task_id,
                                     "answer": t.answer.model_copy(update={"options": item.options})})
        leaks += [f"{item.task_id}: {x}" for x in blind_leaks(shown)]
        orig = t.meta.get("orig_task_id")
        hay = " ".join([item.task_id, item.image, item.question.replace(AUDIT_QUESTION, ""), " ".join(item.options or [])])
        if orig and orig in hay:
            leaks.append(f"{item.task_id}: contains the original task id")
        if re.search(r"clean_twin|restyle|nolabels|-" + "|-".join(f.value for f in FaultType if f is not FaultType.NONE), hay):
            leaks.append(f"{item.task_id}: contains a variant / fault word outside the shared audit prompt")
    return {"n_items": n, "n_leaks": len(leaks), "leaks": leaks[:50]}
