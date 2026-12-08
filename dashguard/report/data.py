"""Load everything the report and the demo app need from a run directory, defensively.

Layout read (every piece optional, nothing here ever raises on a missing or damaged file)::

    <run>/dataset/{manifest.json, tasks.jsonl, specs/, render_meta/, images/, validation/, rejected.json}
    <run>/results/<provider>__<model>__<condition>/{responses.jsonl, scores.jsonl, metrics.json, run_meta.json}
    <run>/validation_mutation.json   <run>/human_review/review.csv   <run>/repro.json

Mock runs (``is_mock``) are separated at load time: ``RunData.runs`` holds real models and baselines
only, ``RunData.mock_runs`` holds the synthetic responders. Report code must never mix them.
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from dashguard.eval.metrics import wilson_interval
from dashguard.models import (
    AuditTruth,
    DashboardSpec,
    ModelResponse,
    RenderMeta,
    Task,
    TaskScore,
    ValidationReport,
)

CONDITION_ORDER = ["image", "text_layer", "question_only"]
BASELINE_NAMES = {
    "always_consistent": "always says consistent",
    "always_faulty_majority_class": "always faulty (majority class)",
    "uniform_random": "uniform random",
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_jsonl_models(path: Path, cls: type) -> list:
    out: list = []
    p = Path(path)
    if not p.exists():
        return out
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(cls.model_validate_json(line))
            except ValueError:
                continue
    return out


def wilson(k: int, n: int) -> tuple[float, float]:
    return wilson_interval(int(k), int(n))


def pct(x: Optional[float], digits: int = 0) -> str:
    return "n/a" if x is None else f"{100 * x:.{digits}f}%"


def entry_text(e: Optional[dict], rate_key: str = "accuracy") -> str:
    """'83% [62-94], n=12' for an accuracy/rate entry from metrics.json."""
    if not e or e.get(rate_key) is None and e.get("rate") is None:
        return "n/a"
    r = e.get(rate_key, e.get("rate"))
    lo, hi = e.get("ci_low"), e.get("ci_high")
    ci = f" [{100 * lo:.0f}–{100 * hi:.0f}]" if lo is not None and hi is not None else ""
    return f"{100 * r:.0f}%{ci}, n={e.get('n', '?')}"


def is_mock_block(block: dict, meta: Optional[dict]) -> bool:
    """True when a metrics 'run' block (or its run_meta) describes a synthetic mock run."""
    key = block.get("key") or {}
    return bool(
        block.get("is_mock")
        or key.get("is_mock")
        or block.get("kind") == "mock"
        or str(key.get("provider", "")).lower() == "mock"
        or (meta or {}).get("is_mock")
        or "[MOCK]" in str(block.get("label", ""))
    )


# --------------------------------------------------------------------------- #
# run entries
# --------------------------------------------------------------------------- #
@dataclass
class RunEntry:
    """One (provider, model, condition) evaluation: its metrics block, run_meta and directory."""

    dirname: str
    block: dict
    meta: Optional[dict] = None
    is_mock: bool = False

    @property
    def key(self) -> dict:
        return self.block.get("key") or {}

    @property
    def provider(self) -> str:
        return str(self.key.get("provider", "?"))

    @property
    def model_id(self) -> str:
        return str(self.key.get("model_id", "?"))

    @property
    def condition(self) -> str:
        return str(self.key.get("condition", "image"))

    @property
    def kind(self) -> str:
        return "mock" if self.is_mock else str(self.block.get("kind") or "model")

    @property
    def is_baseline(self) -> bool:
        return self.kind == "baseline"

    @property
    def entity(self) -> str:
        """Identity of the model across conditions (colour follows this)."""
        return f"{self.provider}/{self.model_id}"

    @property
    def name(self) -> str:
        if self.is_baseline:
            return BASELINE_NAMES.get(self.model_id, self.model_id.replace("_", " ")) + " (baseline)"
        return self.model_id

    @property
    def label(self) -> str:
        c = "" if self.condition == "image" else f" [{self.condition}]"
        return f"{self.name}{c}"

    def get(self, *path: str, default: Any = None) -> Any:
        cur: Any = self.block
        for p in path:
            if not isinstance(cur, dict) or p not in cur:
                return default
            cur = cur[p]
        return cur

    @property
    def overall(self) -> dict:
        return self.block.get("overall") or {}

    @property
    def acc(self) -> Optional[float]:
        return self.overall.get("accuracy")


def sort_runs(runs: Iterable[RunEntry]) -> list[RunEntry]:
    """Models first (best overall accuracy first), then baselines; ties by label (deterministic)."""
    return sorted(
        runs,
        key=lambda r: (r.is_baseline, -(r.acc if r.acc is not None else -1.0), r.label),
    )


# --------------------------------------------------------------------------- #
# RunData
# --------------------------------------------------------------------------- #
@dataclass
class RunData:
    run_dir: Path
    manifest: Optional[dict] = None
    tasks: list[Task] = field(default_factory=list)
    validation: dict[str, ValidationReport] = field(default_factory=dict)  # key: PRE-opaque task id
    rejected: Optional[dict] = None
    mutation: Optional[dict] = None
    review: Optional[list[dict]] = None
    repro: Optional[dict] = None
    runs: list[RunEntry] = field(default_factory=list)  # real models + baselines
    mock_runs: list[RunEntry] = field(default_factory=list)  # synthetic: appendix only
    notes: list[str] = field(default_factory=list)  # load problems (shown in the report)
    _spec_cache: dict = field(default_factory=dict, repr=False)

    # ---- dataset paths ---------------------------------------------------- #
    @property
    def ds(self) -> Path:
        return self.run_dir / "dataset"

    @property
    def by_id(self) -> dict[str, Task]:
        return {t.task_id: t for t in self.tasks}

    # ---- derived ---------------------------------------------------------- #
    @property
    def audits(self) -> list[Task]:
        return [t for t in self.tasks if t.family == "audit"]

    @property
    def probes(self) -> list[Task]:
        return [t for t in self.tasks if t.family == "probe"]

    def orig_id(self, task: Task) -> str:
        return str((task.meta or {}).get("orig_task_id", task.task_id))

    def validation_for(self, task: Task) -> Optional[ValidationReport]:
        return self.validation.get(self.orig_id(task))

    def spec_for(self, task: Task) -> Optional[DashboardSpec]:
        sid = task.spec_id
        if sid not in self._spec_cache:
            p = self.ds / "specs" / f"{sid}.json"
            try:
                self._spec_cache[sid] = DashboardSpec.model_validate_json(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._spec_cache[sid] = None
        return self._spec_cache[sid]

    def meta_for(self, task: Task) -> Optional[RenderMeta]:
        p = self.ds / "render_meta" / f"{task.spec_id}.json"
        try:
            return RenderMeta.model_validate_json(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def image_path(self, task: Task) -> Optional[Path]:
        p = self.ds / task.image_path
        return p if p.is_file() else None

    def run_scores(self, run: RunEntry) -> dict[str, TaskScore]:
        return load_scores(self.run_dir / "results" / run.dirname, run)

    def run_responses(self, run: RunEntry) -> dict[str, ModelResponse]:
        return load_responses(self.run_dir / "results" / run.dirname, run)

    def has_dataset(self) -> bool:
        return bool(self.tasks)

    def real_models(self) -> list[RunEntry]:
        return [r for r in self.runs if r.kind == "model"]

    def baselines(self) -> list[RunEntry]:
        return [r for r in self.runs if r.is_baseline]


def _same_run(obj: Any, run: RunEntry) -> bool:
    return (obj.provider, obj.model_id, obj.condition, obj.is_mock) == (
        run.provider, run.model_id, run.condition, run.is_mock)


def load_scores(results_dir: Path, run: RunEntry) -> dict[str, TaskScore]:
    rows = read_jsonl_models(results_dir / "scores.jsonl", TaskScore)
    return {s.task_id: s for s in rows if _same_run(s, run)}


def load_responses(results_dir: Path, run: RunEntry) -> dict[str, ModelResponse]:
    rows = read_jsonl_models(results_dir / "responses.jsonl", ModelResponse)
    return {r.task_id: r for r in rows if _same_run(r, run)}


def _load_review(path: Path) -> Optional[list[dict]]:
    if not path.is_file():
        return None
    try:
        with path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, csv.Error, UnicodeDecodeError):
        return None


def _load_results(run_dir: Path, tasks: list[Task], notes: list[str]) -> tuple[list[RunEntry], list[RunEntry]]:
    real: list[RunEntry] = []
    mock: list[RunEntry] = []
    rdir = run_dir / "results"
    if not rdir.is_dir():
        return real, mock
    for d in sorted(p for p in rdir.iterdir() if p.is_dir()):
        meta = read_json(d / "run_meta.json")
        metrics = read_json(d / "metrics.json")
        if metrics is None and (d / "scores.jsonl").is_file() and tasks:
            try:  # metrics.json missing: recompute from the scores with the official definitions
                from dashguard.eval.metrics import compute_metrics

                metrics = compute_metrics(tasks, read_jsonl_models(d / "scores.jsonl", TaskScore))
                notes.append(f"{d.name}: metrics.json missing, recomputed from scores.jsonl")
            except Exception as e:  # noqa: BLE001
                notes.append(f"{d.name}: could not compute metrics ({type(e).__name__})")
                continue
        if not isinstance(metrics, dict):
            if (d / "responses.jsonl").is_file():
                notes.append(f"{d.name}: responses present but not scored yet (run `python -m dashguard score`)")
            continue
        for block in list(metrics.get("runs") or []) + list(metrics.get("mock_runs") or []):
            if not isinstance(block, dict):
                continue
            m = meta if isinstance(meta, dict) and _meta_matches(meta, block) else None
            entry = RunEntry(dirname=d.name, block=block, meta=m, is_mock=is_mock_block(block, m or meta))
            (mock if entry.is_mock else real).append(entry)
    return real, mock


def _meta_matches(meta: dict, block: dict) -> bool:
    k = block.get("key") or {}
    return (meta.get("provider"), meta.get("model_id"), meta.get("condition")) == (
        k.get("provider"), k.get("model_id"), k.get("condition"))


def load_run(run_dir: Any) -> RunData:
    """Load a run directory. Never raises for missing/damaged pieces (see ``RunData.notes``)."""
    run_dir = Path(run_dir)
    rd = RunData(run_dir=run_dir)
    ds = rd.ds
    m = read_json(ds / "manifest.json")
    rd.manifest = m if isinstance(m, dict) else None
    rd.tasks = read_jsonl_models(ds / "tasks.jsonl", Task)
    if (ds / "tasks.jsonl").exists() and not rd.tasks:
        rd.notes.append("dataset/tasks.jsonl is empty or unreadable")
    vdir = ds / "validation"
    if vdir.is_dir():
        for p in sorted(vdir.glob("*.json")):
            try:
                rep = ValidationReport.model_validate_json(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rd.notes.append(f"validation/{p.name} unreadable")
                continue
            rd.validation[p.stem] = rep
    rj = read_json(ds / "rejected.json")
    rd.rejected = rj if isinstance(rj, dict) else None
    mj = read_json(run_dir / "validation_mutation.json")
    rd.mutation = mj if isinstance(mj, dict) and "n_mutants" in mj else None
    rd.review = _load_review(run_dir / "human_review" / "review.csv")
    rp = read_json(run_dir / "repro.json")
    rd.repro = rp if isinstance(rp, dict) else None
    rd.runs, rd.mock_runs = _load_results(run_dir, rd.tasks, rd.notes)
    rd.runs = sort_runs(rd.runs)
    rd.mock_runs = sorted(rd.mock_runs, key=lambda r: r.label)
    return rd


# --------------------------------------------------------------------------- #
# dataset statistics
# --------------------------------------------------------------------------- #
def truth_fault_type(task: Task) -> Optional[str]:
    """Audit fault type of the truth ('none' for clean). None for probes."""
    if task.family != "audit":
        return None
    try:
        return AuditTruth.model_validate(task.answer.value).fault_type.value
    except ValueError:
        return None


def dataset_counts(tasks: list[Task]) -> dict[str, dict[str, int]]:
    """Counts used by the balance plots (computed from tasks.jsonl, not trusted from the manifest)."""
    def c(keyfn, subset=None):
        return dict(sorted(Counter(keyfn(t) for t in (subset if subset is not None else tasks)).items(),
                           key=lambda kv: str(kv[0])))

    audits = [t for t in tasks if t.family == "audit"]
    probes = [t for t in tasks if t.family == "probe"]
    return {
        "family": c(lambda t: t.family),
        "variant": c(lambda t: t.variant),
        "audit_fault": c(lambda t: truth_fault_type(t) or "?", audits),
        "audit_base_fault": c(lambda t: truth_fault_type(t) or "?", [t for t in audits if t.variant == "base"]),
        "domain": c(lambda t: str(t.meta.get("domain", "?"))),
        "theme": c(lambda t: str(t.meta.get("theme", "?"))),
        "difficulty": c(lambda t: int(t.difficulty)),
        "probe_type": c(lambda t: t.probe_type or "?", probes),
        "visual_dependence": c(lambda t: t.visual_dependence),
        "n_groups": {"groups": len({t.group_id for t in tasks})},
        "n_images": {"images": len({t.spec_id for t in tasks})},
    }


def probe_type_by_modality(tasks: list[Task]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for t in tasks:
        if t.family == "probe":
            out[t.probe_type or "?"][t.visual_dependence] += 1
    return {k: dict(v) for k, v in sorted(out.items())}


def validation_check_stats(reports: Iterable[ValidationReport]) -> list[dict]:
    """Per check: n evaluated, passed, failed-as-error, failed-as-warning, pass rate with Wilson CI."""
    acc: dict[str, dict[str, int]] = defaultdict(lambda: {"n": 0, "passed": 0, "error": 0, "warn": 0})
    for rep in reports:
        for c in rep.checks:
            a = acc[c.name]
            a["n"] += 1
            if c.passed:
                a["passed"] += 1
            elif c.severity == "warn":
                a["warn"] += 1
            else:
                a["error"] += 1
    out = []
    for name, a in sorted(acc.items()):
        lo, hi = wilson(a["passed"], a["n"])
        out.append({"name": name, **a, "rate": a["passed"] / a["n"] if a["n"] else None,
                    "ci_low": lo, "ci_high": hi})
    return out


def review_summary(rows: Optional[list[dict]]) -> Optional[dict]:
    """Tolerant summary of the human-review CSV: how many rows, how many have a verdict.

    The verdict column is the first header containing 'verdict', 'agree', 'correct' or 'ok' (case
    insensitive); its non-empty values are counted. Any other CSV still gives n_rows."""
    if rows is None:
        return None
    cols = list(rows[0].keys()) if rows else []
    vcol = next((c for c in cols if any(k in c.lower() for k in ("verdict", "agree", "correct", "ok"))), None)
    values = [str(r.get(vcol, "")).strip() for r in rows] if vcol else []
    filled = [v for v in values if v]
    return {
        "n_rows": len(rows),
        "verdict_column": vcol,
        "n_reviewed": len(filled),
        "verdicts": dict(sorted(Counter(v.lower() for v in filled).items())),
        "columns": cols,
    }
