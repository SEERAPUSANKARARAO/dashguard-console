"""Dataset build pipeline: scenario -> fault -> tasks -> render -> validate -> dataset + blind pack.

This module only orchestrates. All task logic lives in the module packages.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from dashguard.io import dump_json, read_jsonl, write_jsonl
from dashguard.models import (
    BlindItem,
    BuildConfig,
    DashboardSpec,
    FaultType,
    RenderMeta,
    Task,
    TaskDraft,
    ValidationReport,
    to_blind_item,
)


# --------------------------------------------------------------------------- #
# planning
# --------------------------------------------------------------------------- #
def plan_groups(cfg: BuildConfig) -> list[dict]:
    """Deterministic, stratified plan: balanced over fault type, domain, complexity, theme."""
    plan: list[dict] = []
    idx = 0
    restyle_every = max(1, round(1.0 / max(cfg.restyle_fraction, 1e-6)))
    fault_cycle = [(f, cfg.n_per_fault) for f in cfg.fault_types] + [("none", cfg.n_clean)]
    for ftype, n in fault_cycle:
        for i in range(n):
            cx_pool = [c for c in cfg.complexities if c >= 2] if ftype != "none" else cfg.complexities
            cx_pool = cx_pool or [2]
            if cfg.tier == "standard":  # the frozen plan (note: with 12 groups per type it only uses 2 of the 4 themes)
                dom_i, theme_i = i, i + idx
            else:  # other tiers: domains and themes cycle with the global group index, so both stay balanced
                dom_i, theme_i = idx, idx
            plan.append(
                dict(
                    group_seed=cfg.seed + idx,
                    fault_type=ftype,
                    domain=cfg.domains[dom_i % len(cfg.domains)],
                    complexity=cx_pool[(i // len(cfg.domains)) % len(cx_pool)],
                    theme=cfg.themes[theme_i % len(cfg.themes)],
                    restyle=(ftype != "none" and i % restyle_every == 0),
                )
            )
            idx += 1
    return plan


# --------------------------------------------------------------------------- #
# workers (top level so they can be pickled)
# --------------------------------------------------------------------------- #
def _render_one(args: tuple[str, str, str]) -> tuple[str, Optional[str]]:
    spec_json, png_path, meta_path = args
    try:
        from dashguard.render import render_dashboard

        spec = DashboardSpec.model_validate_json(spec_json)
        meta = render_dashboard(spec, png_path)
        Path(meta_path).write_text(meta.model_dump_json(), encoding="utf-8")
        return spec.spec_id, None
    except Exception:  # noqa: BLE001
        return json.loads(spec_json)["spec_id"], traceback.format_exc()


def _validate_one(args: tuple[str, str, str, str]) -> tuple[str, str]:
    task_json, spec_json, meta_json, png_path = args
    from dashguard.validate import validate_task

    task = Task.model_validate_json(task_json)
    try:
        rep = validate_task(
            task,
            DashboardSpec.model_validate_json(spec_json),
            RenderMeta.model_validate_json(meta_json),
            png_path,
            task.fault,
        )
    except Exception:  # noqa: BLE001
        from dashguard.models import CheckResult

        rep = ValidationReport(
            task_id=task.task_id,
            passed=False,
            checks=[CheckResult(name="validator_crash", passed=False, detail=traceback.format_exc()[-800:])],
        )
    return task.task_id, rep.model_dump_json()


def _map(fn: Callable, items: list, workers: int):
    if workers <= 1 or len(items) < 4:
        return [fn(x) for x in items]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items, chunksize=4))


def _opaque(prefix: str, key: str, salt: str) -> str:
    return prefix + hashlib.sha256(f"{salt}|{key}".encode()).hexdigest()[:10]


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #
def build_dataset(
    cfg: BuildConfig,
    out_dir: str | Path,
    workers: int | None = None,
    validate: bool = True,
    log: Callable[[str], None] = print,
) -> Path:
    """Build ``<out_dir>/dataset``. Returns the dataset directory."""
    from dashguard.tasks import build_group

    ds = Path(out_dir) / "dataset"
    if ds.exists():
        shutil.rmtree(ds)
    for sub in ("specs", "render_meta", "validation", "images"):
        (ds / sub).mkdir(parents=True, exist_ok=True)
    workers = workers if workers is not None else max(1, min(8, (os.cpu_count() or 2) - 1))

    # 1. build task drafts group by group (never let one bad group kill the run)
    drafts: list[TaskDraft] = []
    errors: list[dict] = []
    plan = plan_groups(cfg)
    for p in plan:
        for attempt in range(3):
            seed = p["group_seed"] + attempt * 1_000_003
            try:
                gd = build_group(
                    seed,
                    FaultType(p["fault_type"]),
                    p["domain"],
                    p["complexity"],
                    p["theme"],
                    n_probes=cfg.probes_per_group,
                    restyle=p["restyle"],
                    tier=cfg.tier,
                )
                for d in gd:
                    d.task.meta.setdefault("domain", d.spec.domain)
                    d.task.meta.setdefault("theme", d.spec.theme.name)
                    d.task.meta.setdefault("complexity", p["complexity"])
                    d.task.meta.setdefault("planned_fault_type", p["fault_type"])
                drafts.extend(gd)
                break
            except Exception:  # noqa: BLE001
                errors.append({"plan": p, "attempt": attempt, "error": traceback.format_exc()[-1200:]})
    log(f"built {len(drafts)} task drafts from {len(plan)} groups ({len(errors)} build errors)")

    # 2. unique specs
    specs: dict[str, DashboardSpec] = {}
    for d in drafts:
        sid = d.spec.spec_id
        if sid in specs:
            if specs[sid].pixel_hash() != d.spec.pixel_hash():
                raise RuntimeError(f"spec_id collision with different content: {sid}")
        else:
            specs[sid] = d.spec
    for sid, spec in specs.items():
        (ds / "specs" / f"{sid}.json").write_text(spec.model_dump_json(indent=1), encoding="utf-8")

    # 3. render
    jobs = [
        (s.model_dump_json(), str(ds / "images" / f"{sid}.png"), str(ds / "render_meta" / f"{sid}.json"))
        for sid, s in specs.items()
    ]
    render_errs = [(sid, e) for sid, e in _map(_render_one, jobs, workers) if e]
    for sid, e in render_errs:
        errors.append({"spec_id": sid, "stage": "render", "error": e[-1200:]})
    bad_specs = {sid for sid, _ in render_errs}
    log(f"rendered {len(specs) - len(bad_specs)} images ({len(bad_specs)} failures)")

    # 4. validate
    tasks = [d.task for d in drafts if d.spec.spec_id not in bad_specs]
    reports: dict[str, ValidationReport] = {}
    if validate:
        vjobs = []
        for d in drafts:
            if d.spec.spec_id in bad_specs:
                continue
            sid = d.spec.spec_id
            vjobs.append(
                (
                    d.task.model_dump_json(),
                    (ds / "specs" / f"{sid}.json").read_text(encoding="utf-8"),
                    (ds / "render_meta" / f"{sid}.json").read_text(encoding="utf-8"),
                    str(ds / "images" / f"{sid}.png"),
                )
            )
        for tid, rj in _map(_validate_one, vjobs, workers):
            reports[tid] = ValidationReport.model_validate_json(rj)
    accepted: list[Task] = []
    rejected: list[dict] = []
    for t in tasks:
        r = reports.get(t.task_id)
        if r is not None:
            dump_json(ds / "validation" / f"{t.task_id}.json", r)
        if r is not None and not r.passed:
            rejected.append(
                {"task_id": t.task_id, "failed": [c.name for c in r.checks if not c.passed and c.severity == "error"]}
            )
        else:
            accepted.append(t)
    log(f"validated: {len(accepted)} accepted, {len(rejected)} rejected" if validate else f"validation skipped: {len(accepted)} tasks kept")
    for r in rejected[:10]:
        log(f"  rejected {r['task_id']}: {', '.join(r['failed'])}")

    # 5. opaque public ids (the hidden dataset keeps the original id in meta)
    salt = hashlib.sha256(f"{cfg.seed}".encode()).hexdigest()[:8]
    final: list[Task] = []
    for t in accepted:
        t = t.model_copy(deep=True)
        t.meta["orig_task_id"] = t.task_id
        t.task_id = _opaque("t", t.task_id, salt)
        final.append(t)
    final.sort(key=lambda t: t.task_id)
    ids = [t.task_id for t in final]
    if len(set(ids)) != len(ids):
        raise RuntimeError("opaque task id collision")
    write_jsonl(ds / "tasks.jsonl", final)
    if rejected or errors:
        (ds / "rejected.json").write_text(json.dumps({"rejected": rejected, "build_errors": errors}, indent=1))

    # 6. blind pack + manifest
    export_blind_pack(ds, salt=salt)
    manifest = _manifest(cfg, final, specs, rejected, errors)
    dump_json(ds / "manifest.json", manifest)
    log(f"dataset written to {ds}: {len(final)} tasks, {len(specs)} unique images")
    return ds


def export_blind_pack(dataset_dir: str | Path, salt: str = "", shuffle_seed: int = 7) -> Path:
    """Write ``<dataset>/blind``: opaque image names + questions only. Safe to hand to evaluated models."""
    import random

    ds = Path(dataset_dir)
    blind = ds / "blind"
    if blind.exists():
        shutil.rmtree(blind)
    (blind / "images").mkdir(parents=True)
    tasks = list(read_jsonl(ds / "tasks.jsonl", Task))
    items: list[BlindItem] = []
    copied: dict[str, str] = {}
    for t in tasks:
        sid = Path(t.image_path).stem
        if sid not in copied:
            name = hashlib.sha256(f"{salt}|img|{sid}".encode()).hexdigest()[:14] + ".png"
            shutil.copyfile(ds / t.image_path, blind / "images" / name)
            copied[sid] = f"images/{name}"
        items.append(to_blind_item(t).model_copy(update={"image": copied[sid]}))
    random.Random(shuffle_seed).shuffle(items)  # break pair adjacency and group ordering
    write_jsonl(blind / "questions.jsonl", items)
    return blind


def _manifest(cfg, tasks: list[Task], specs, rejected, errors) -> dict:
    def cnt(f):
        return dict(sorted(Counter(f(t) for t in tasks).items()))

    import matplotlib
    import numpy
    import pydantic

    fp = hashlib.sha256()
    for t in tasks:
        fp.update(t.model_dump_json().encode())
    config = cfg.model_dump(mode="json")
    if cfg.tier == "standard":  # the standard manifest stays byte-identical to the frozen one
        config.pop("tier", None)
    return {
        "dashguard_version": "0.1.0",
        "config": config,
        "n_tasks": len(tasks),
        "n_unique_images": len(specs),
        "n_rejected_by_validation": len(rejected),
        "n_build_errors": len(errors),
        "by_family": cnt(lambda t: t.family),
        "by_variant": cnt(lambda t: t.variant),
        "by_fault_type_audit_base": dict(
            sorted(
                Counter(
                    (t.fault.fault_type.value if t.fault else "none")
                    for t in tasks
                    if t.family == "audit" and t.variant == "base"
                ).items()
            )
        ),
        "by_probe_type": cnt(lambda t: t.probe_type or "-"),
        "by_domain": cnt(lambda t: t.meta.get("domain", "?")),
        "by_theme": cnt(lambda t: t.meta.get("theme", "?")),
        "by_difficulty": cnt(lambda t: t.difficulty),
        "tasks_sha256": fp.hexdigest(),
        **({"tier": cfg.tier} if cfg.tier != "standard" else {}),
        "versions": {
            "python": sys.version.split()[0],
            "matplotlib": matplotlib.__version__,
            "numpy": numpy.__version__,
            "pydantic": pydantic.__version__,
            "platform": platform.platform(),
        },
    }
