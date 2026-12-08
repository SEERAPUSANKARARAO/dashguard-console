"""Command line interface: ``python -m dashguard <command>``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dashguard.io import dump_json, read_jsonl
from dashguard.models import BuildConfig, DashboardSpec, RenderMeta, Task
from dashguard.tiers import TIER_NAMES, get_tier


def _load_items(ds: Path):
    tasks = list(read_jsonl(ds / "tasks.jsonl", Task))
    items = []
    for t in tasks:
        sid = Path(t.image_path).stem
        spec = DashboardSpec.model_validate_json((ds / "specs" / f"{sid}.json").read_text())
        meta = RenderMeta.model_validate_json((ds / "render_meta" / f"{sid}.json").read_text())
        items.append((t, spec, meta, ds / t.image_path))
    return items


def cmd_build(a) -> int:
    from dashguard.pipeline import build_dataset

    tier = get_tier(a.tier)
    pick = lambda v, d: d if v is None else v  # noqa: E731 - CLI value, else the tier's default
    cfg = BuildConfig(
        seed=pick(a.seed, tier.default_seed), n_per_fault=pick(a.n_per_fault, tier.n_per_fault),
        n_clean=pick(a.n_clean, tier.n_clean), probes_per_group=pick(a.probes, tier.probes_per_group),
        complexities=list(tier.complexities), tier=tier.name)
    if a.smoke:
        cfg = BuildConfig(seed=pick(a.seed, tier.default_seed), n_per_fault=2, n_clean=2, probes_per_group=2,
                          complexities=list(tier.complexities), tier=tier.name)
    ds = build_dataset(cfg, a.out, workers=a.workers, validate=not a.no_validate)
    print(f"OK dataset: {ds}")
    return 0


def cmd_mutation(a) -> int:
    from dashguard.validate import run_mutation_suite

    ds = Path(a.out) / "dataset"
    rep = run_mutation_suite(_load_items(ds), seed=a.seed)
    dump_json(Path(a.out) / "validation_mutation.json", rep)
    print(json.dumps({k: rep[k] for k in ("n_mutants", "n_caught", "catch_rate") if k in rep}, indent=1))
    return 0


def cmd_review(a) -> int:
    from dashguard.validate import build_review_sheet

    ds = Path(a.out) / "dataset"
    p = build_review_sheet(_load_items(ds), Path(a.out) / "human_review", n=a.n, seed=a.seed)
    print(f"review sheet: {p}")
    return 0


def _ds(a) -> Path:
    return Path(a.out) / "dataset"


def cmd_eval(a) -> int:
    """Run a provider over the blind pack, then score. mock/baselines get hidden truth by design."""
    from dashguard.eval import export_text_layer_pack, get_provider, run_dir_name, run_eval, score_responses

    ds = _ds(a)
    kw: dict = {}
    if a.provider == "mock":
        kw["truth"] = ds / "tasks.jsonl"
    elif a.provider == "file":
        kw["path"] = a.answers
    elif a.max_tokens and a.provider.lower() in ("anthropic", "openai", "gemini", "google", "groq", "openrouter"):
        kw["max_tokens"] = a.max_tokens
    prov = get_provider(a.provider, **kw)
    tlp = None
    if a.condition == "text_layer":
        tlp = export_text_layer_pack(ds, Path(a.out) / "text_layer_pack")
    rdir = Path(a.out) / "results" / run_dir_name(a.provider, a.model, a.condition)
    resp = run_eval(
        ds / "blind", prov, a.model, rdir, condition=a.condition, limit=a.limit,
        concurrency=a.concurrency, text_layer_pack=tlp,
    )
    score_responses(ds / "tasks.jsonl", resp, rdir)
    print(f"results: {rdir}")
    return 0


def cmd_score(a) -> int:
    from dashguard.eval import score_responses

    rdir = Path(a.responses).parent
    score_responses(_ds(a) / "tasks.jsonl", a.responses, rdir)
    print(f"scored into {rdir}")
    return 0


def cmd_baselines(a) -> int:
    from dashguard.eval import get_provider, run_dir_name, run_eval, score_responses

    ds = _ds(a)
    for name in ("always_consistent", "always_faulty_majority_class", "uniform_random"):
        kw = {"tasks": ds / "tasks.jsonl"} if name == "always_faulty_majority_class" else {}
        prov = get_provider(f"baseline:{name}", **kw)
        rdir = Path(a.out) / "results" / run_dir_name("baseline", name, "image")
        resp = run_eval(ds / "blind", prov, name, rdir, condition="image", concurrency=1, show_progress=False)
        score_responses(ds / "tasks.jsonl", resp, rdir)
        print("baseline done:", name)
    return 0


def cmd_export_prompts(a) -> int:
    """Write prompts.jsonl for out-of-band answering (e.g. Claude Code subagents / any chat UI)."""
    from dashguard.eval import export_prompt_pack, export_text_layer_pack

    ds = _ds(a)
    tlp = None
    if a.condition == "text_layer":
        tlp = export_text_layer_pack(ds, Path(a.out) / "text_layer_pack")
    p = export_prompt_pack(ds / "blind", a.dest, condition=a.condition, text_layer_pack=tlp)
    print(f"prompt pack: {p}")
    return 0


def cmd_import_answers(a) -> int:
    from dashguard.eval import import_answers, run_dir_name, score_responses

    ds = _ds(a)
    rdir = Path(a.out) / "results" / run_dir_name("file", a.model, a.condition)
    tlp = None
    if a.condition == "text_layer":
        tlp = Path(a.out) / "text_layer_pack"
    resp = import_answers(a.answers, ds / "blind", a.model, rdir, condition=a.condition, text_layer_pack=tlp)
    score_responses(ds / "tasks.jsonl", resp, rdir)
    print(f"imported + scored: {rdir}")
    return 0


def cmd_repro(a) -> int:
    """Rebuild the dataset from its manifest config into a temp dir and compare hashes (repeatability evidence)."""
    import hashlib
    import tempfile

    from dashguard.pipeline import build_dataset

    ds = _ds(a)
    man = json.loads((ds / "manifest.json").read_text())
    cfg = BuildConfig.model_validate(man["config"])
    with tempfile.TemporaryDirectory(prefix="dg_repro_") as td:
        ds2 = build_dataset(cfg, td, workers=a.workers, validate=False, log=lambda *_: None)
        man2 = json.loads((ds2 / "manifest.json").read_text())

        def sha(p: Path) -> str:
            return hashlib.sha256(p.read_bytes()).hexdigest()

        imgs1 = {p.name: sha(p) for p in sorted((ds / "images").glob("*.png"))}
        imgs2 = {p.name: sha(p) for p in sorted((ds2 / "images").glob("*.png"))}
        mism = sorted(k for k in imgs1 if imgs1[k] != imgs2.get(k))
        missing = sorted(set(imgs1) ^ set(imgs2))
        res = {
            "seed": cfg.seed,
            **({"tier": cfg.tier} if cfg.tier != "standard" else {}),
            "tasks_sha256_a": man["tasks_sha256"],
            "tasks_sha256_b": man2["tasks_sha256"],
            "n_images": len(imgs1),
            "image_hash_mismatches": len(mism) + len(missing),
            "identical": man["tasks_sha256"] == man2["tasks_sha256"] and not mism and not missing,
        }
    dump_json(Path(a.out) / "repro.json", res)
    print(json.dumps(res, indent=1))
    return 0 if res["identical"] else 1


def cmd_report(a) -> int:
    from dashguard.report import build_report

    p = build_report(Path(a.out))
    print(f"report: {p}")
    return 0


def cmd_serve(a) -> int:
    try:
        from dashguard.web.server import serve
    except ImportError as e:  # fastapi / uvicorn are in the optional "web" extra
        print(f"The console needs the web extra: pip install -e '.[web]'  ({e})", file=sys.stderr)
        return 2
    serve(a.runs, host=a.host, port=a.port, open_browser=a.open)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="dashguard", description="DashGuard Bench")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="generate dataset (images, tasks, validation, blind pack)")
    b.add_argument("--out", required=True)
    b.add_argument("--tier", choices=list(TIER_NAMES), default="standard",
                   help="difficulty tier: standard (default, the frozen dataset) or hard (see dashguard/tiers.py)")
    b.add_argument("--seed", type=int, default=None, help="default: the tier's seed (standard 20261204)")
    b.add_argument("--n-per-fault", type=int, default=None, help="default: the tier's value (standard 12)")
    b.add_argument("--n-clean", type=int, default=None, help="default: the tier's value (standard 12)")
    b.add_argument("--probes", type=int, default=None, help="default: the tier's value (standard 2)")
    b.add_argument("--workers", type=int, default=None)
    b.add_argument("--smoke", action="store_true", help="tiny dataset for a quick end-to-end check")
    b.add_argument("--no-validate", action="store_true", help="development only: skip task validation")
    b.set_defaults(fn=cmd_build)

    m = sub.add_parser("mutation", help="mutation testing of the validators")
    m.add_argument("--out", required=True)
    m.add_argument("--seed", type=int, default=0)
    m.set_defaults(fn=cmd_mutation)

    r = sub.add_parser("review-sheet", help="human review sheet for a random sample")
    r.add_argument("--out", required=True)
    r.add_argument("--n", type=int, default=60)
    r.add_argument("--seed", type=int, default=0)
    r.set_defaults(fn=cmd_review)

    e = sub.add_parser("eval", help="run a model (or baseline/mock) over the blind pack and score it")
    e.add_argument("--out", required=True)
    e.add_argument("--provider", required=True, help="anthropic|openai|gemini|groq|openrouter|claude_cli|mock|file")
    e.add_argument("--model", required=True)
    e.add_argument("--condition", default="image", choices=["image", "question_only", "text_layer"])
    e.add_argument("--limit", type=int, default=None)
    e.add_argument("--concurrency", type=int, default=4)
    e.add_argument("--answers", default=None, help="answers.jsonl for --provider file")
    e.add_argument("--max-tokens", type=int, default=None,
                   help="output-token cap for API providers (default: provider default, 8192); lower it on rate-limited free tiers")
    e.set_defaults(fn=cmd_eval)

    s = sub.add_parser("score", help="score an out-of-band responses.jsonl")
    s.add_argument("--out", required=True)
    s.add_argument("--responses", required=True)
    s.set_defaults(fn=cmd_score)

    ep = sub.add_parser("export-prompts", help="export prompts.jsonl for out-of-band answering")
    ep.add_argument("--out", required=True)
    ep.add_argument("--dest", required=True)
    ep.add_argument("--condition", default="image", choices=["image", "question_only", "text_layer"])
    ep.set_defaults(fn=cmd_export_prompts)

    ia = sub.add_parser("import-answers", help="import + score out-of-band answers.jsonl ({task_id, raw_text})")
    ia.add_argument("--out", required=True)
    ia.add_argument("--answers", required=True)
    ia.add_argument("--model", required=True, help="name of the model that produced the answers")
    ia.add_argument("--condition", default="image", choices=["image", "question_only", "text_layer"])
    ia.set_defaults(fn=cmd_import_answers)

    bl = sub.add_parser("baselines", help="run deterministic no-API baselines")
    bl.add_argument("--out", required=True)
    bl.set_defaults(fn=cmd_baselines)

    rr = sub.add_parser("repro", help="rebuild from the manifest and compare hashes (repeatability check)")
    rr.add_argument("--out", required=True)
    rr.add_argument("--workers", type=int, default=None)
    rr.set_defaults(fn=cmd_repro)

    rp = sub.add_parser("report", help="build the evaluation report")
    rp.add_argument("--out", required=True)
    rp.set_defaults(fn=cmd_report)

    sv = sub.add_parser("serve", help="open the DashGuard Console (local, read-only web app over a runs/ folder)")
    sv.add_argument("--runs", default="runs", help="folder holding run directories (default: runs)")
    sv.add_argument("--host", default="127.0.0.1", help="bind address (default: loopback only)")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--open", action="store_true", help="open the page in your browser")
    sv.set_defaults(fn=cmd_serve)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
