"""Assemble the DashGuard Bench evaluation report (HTML + Markdown + SVG figures) for a run directory.

``build_report(run_dir)`` never raises for missing pieces: absent evidence becomes a 'not run yet'
panel, and no number is ever invented. Mock runs (``is_mock``) are shown only in a labelled appendix.
"""
from __future__ import annotations

import base64
import io
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageDraw

from dashguard.models import CAPABILITIES, FAULT_VISUAL_DEPENDENCE, AuditTruth, FaultType, Task
from dashguard.report import charts as C
from dashguard.report.data import (
    CONDITION_ORDER,
    RunData,
    RunEntry,
    dataset_counts,
    load_run,
    pct,
    probe_type_by_modality,
    review_summary,
    truth_fault_type,
    validation_check_stats,
    wilson,
)
from dashguard.report.describe import (
    CAPABILITY_LABELS,
    ERROR_LABELS,
    FAULT_LABELS,
    FAULT_PLAIN,
    MODALITY_LABELS,
    PROBE_LABELS,
    capability_label,
    describe_answer,
    describe_evidence,
    describe_question,
    fault_label,
    probe_label,
)
from dashguard.report.doc import (
    Bullets, Callout, Card, CheckItem, Checklist, Code, Doc, Figure, Gallery, MockBox, NotRun, Para, RawHtml,
    Section, SubHead, Table, Tile, Tiles, render_html, render_md,
)
from dashguard.report.findings import Finding, ci_text, generate_findings, norm

AWS_URL = ("https://aws.amazon.com/blogs/machine-learning/how-an-aws-team-detects-dashboard-content-failures-"
           "at-scale-using-amazon-bedrock/")
FAULT_ORDER = [f.value for f in FaultType if f is not FaultType.NONE]
FAULT_ROWS = FAULT_ORDER + ["none"]
ERROR_ORDER = ["false_alarm", "missed_fault", "wrong_class", "wrong_widget", "wrong_value", "format_error", "empty"]
COND_LABEL = {"image": "image", "text_layer": "text layer (no image)", "question_only": "question only (no image)"}
GALLERY_PROBES = ["bar_read_value", "line_series_colour", "status_colour_of", "table_lookup", "read_kpi"]


def _cell(e: Optional[dict], with_n: bool = True) -> str:
    n = norm(e) if e and ("accuracy" in e or "rate" in e) else None
    if not n:
        return "n/a"
    ci = f" [{100 * n['ci_low']:.0f}–{100 * n['ci_high']:.0f}]" if n.get("ci_low") is not None else ""
    return f"{100 * n['rate']:.0f}%{ci}" + (f" n={n['n']}" if with_n else "")


def _rate_e(e: Optional[dict]) -> Optional[dict]:
    """Chart entry {rate, ci_low, ci_high} from an accuracy/rate entry (None when n == 0)."""
    n = norm(e)
    return None if not n else {"rate": n["rate"], "ci_low": n["ci_low"], "ci_high": n["ci_high"], "n": n["n"]}


class Builder:
    def __init__(self, rd: RunData):
        self.rd = rd
        self.figs: list[Figure] = []
        self._scores: dict[str, dict] = {}
        self._resp: dict[str, dict] = {}

    # ------------------------------------------------------------------ helpers
    def fig(self, chart: C.Chart, title: str, shows: str, proves: str, table: Optional[Table] = None) -> Figure:
        f = Figure(chart=chart, title=title, shows=shows, proves=proves, table=table, filename=f"{chart.name}.svg")
        self.figs.append(f)
        return f

    @property
    def lb(self) -> list[RunEntry]:
        """Leaderboard runs: real models and baselines, image condition (mock never)."""
        return [r for r in self.rd.runs if r.condition == "image"]

    def scores(self, run: RunEntry) -> dict:
        if run.dirname not in self._scores:
            self._scores[run.dirname + run.label] = self.rd.run_scores(run)
        return self._scores[run.dirname + run.label]

    # ------------------------------------------------------------------ top level
    def build(self) -> Doc:
        rd = self.rd
        n = len(rd.tasks)
        meta = [f"run: {rd.run_dir.name}"]
        if rd.manifest:
            cfg = rd.manifest.get("config") or {}
            if "seed" in cfg:
                meta.append(f"seed: {cfg['seed']}")
            if rd.manifest.get("tasks_sha256"):
                meta.append(f"tasks sha256: {str(rd.manifest['tasks_sha256'])[:12]}")
        meta.append(f"tasks: {n}")
        meta.append(f"real model runs: {len(rd.real_models())}")
        sections = [
            self.s_summary(), self.s_problem(), self.s_represent(), self.s_dataset(), self.s_validation(),
            self.s_results(), self.s_findings(), self.s_limits(), self.s_declarations(),
        ]
        if rd.mock_runs:
            sections.append(self.s_mock())
        return Doc(
            title="DashGuard Bench: can multimodal models tell when a dashboard is wrong?",
            subtitle=("A synthetic visual task factory that renders business dashboards with controlled content-integrity "
                      "faults, derives the reference answers from code, validates them independently, and measures whether "
                      "frontier models can detect, classify and localise the fault."),
            meta=meta, sections=sections,
            footer=("Generated by `python -m dashguard report`. Every number on this page is read from the run directory; "
                    "nothing is typed in by hand. Mock runs, if any, appear only in the labelled appendix."),
        )

    # ------------------------------------------------------------------ summary
    def checklist(self) -> Checklist:
        rd = self.rd
        items: list[CheckItem] = []
        n = len(rd.tasks)
        if n:
            c = dataset_counts(rd.tasks)
            items.append(CheckItem("Dataset built", "ok",
                                   f"{n} tasks on {c['n_images']['images']} images from {c['n_groups']['groups']} scenarios."))
        else:
            items.append(CheckItem("Dataset built", "missing", "No dataset/tasks.jsonl found."))
        if rd.validation and n:
            covered = sum(1 for t in rd.tasks if rd.validation_for(t) is not None)
            ok = sum(r.passed for r in rd.validation.values())
            items.append(CheckItem("Independent validation", "ok" if covered == n else "partial",
                                   f"{ok} of {len(rd.validation)} generated tasks passed all error checks; "
                                   f"{covered} of {n} shipped tasks have a report."))
        else:
            items.append(CheckItem("Independent validation", "missing", "No validation reports in dataset/validation/."))
        if rd.mutation:
            m = rd.mutation
            items.append(CheckItem("Mutation testing", "ok",
                                   f"{m.get('n_caught')} of {m.get('n_mutants')} corrupted tasks caught."))
        else:
            items.append(CheckItem("Mutation testing", "missing", "validation_mutation.json not found."))
        if rd.repro:
            same = bool(rd.repro.get("identical")) and not rd.repro.get("image_hash_mismatches")
            items.append(CheckItem("Reproducibility", "ok" if same else "partial",
                                   "Two builds from the same seed are identical." if same
                                   else "Two builds from the same seed differ (see Validation)."))
        else:
            items.append(CheckItem("Reproducibility", "missing", "repro.json not found."))
        rs = review_summary(rd.review)
        if rs is None:
            items.append(CheckItem("Human review", "missing", "No human_review/review.csv."))
        else:
            items.append(CheckItem("Human review", "ok" if rs["n_reviewed"] else "partial",
                                   f"{rs['n_reviewed']} of {rs['n_rows']} sampled tasks have a verdict."))
        bl = rd.baselines()
        items.append(CheckItem("No-model baselines", "ok" if bl else "missing",
                               ", ".join(sorted({b.model_id for b in bl})) if bl else "Run `python -m dashguard baselines`."))
        models = rd.real_models()
        img_models = sorted({r.name for r in models if r.condition == "image"})
        items.append(CheckItem("Model runs", "ok" if img_models else "missing",
                               ", ".join(img_models) if img_models else "No real model has been evaluated yet."))
        conds: dict[str, set] = {}
        for r in models:
            conds.setdefault(r.entity, set()).add(r.condition)
        best = max((len(v & set(CONDITION_ORDER)) for v in conds.values()), default=0)
        full_models = sorted(k for k, v in conds.items() if len(v & set(CONDITION_ORDER)) >= 3)
        has_img = any("image" in v for v in conds.values())
        items.append(CheckItem(
            "Vision versus text-only", "ok" if best >= 3 and has_img else ("partial" if best >= 2 else "missing"),
            "image, text-layer and question-only runs exist for {} model(s): {}.".format(len(full_models), ", ".join(full_models)) if best >= 3 else
            ("Two conditions exist for one model." if best == 2 else "Needs the same model in image, text_layer and question_only conditions.")))
        if models:
            # A failed call (network, quota) is scored as a wrong answer, so it silently understates accuracy.
            bad = [(r.label, int((r.get("api_error_rate", default={}) or {}).get("k") or 0)) for r in models]
            bad = [(label, k) for label, k in bad if k > 0]
            items.append(CheckItem(
                "Every model call answered", "partial" if bad else "ok",
                ("; ".join("{}: {} failed call(s)".format(label, k) for label, k in bad)
                 + ". Failed calls are scored as wrong, so these accuracies are understated until the tasks are re-run.") if bad
                else "No API errors in {} model run(s).".format(len(models))))
        return Checklist(items)

    def s_summary(self) -> Section:
        rd = self.rd
        blocks: list = [Para(
            "Dashboards are how operations teams decide what to do next. When a number, a bar, a panel or a status light "
            "on one of them is wrong, nothing crashes and nothing alerts, so people act on bad information. DashGuard Bench "
            "tests whether multimodal models can notice that, using synthetic dashboards where the truth is known by construction.",
            lede=True)]
        tiles: list[Tile] = []
        c = dataset_counts(rd.tasks) if rd.tasks else None
        if c:
            tiles.append(Tile("Tasks", f"{len(rd.tasks)}", f"{c['family'].get('audit', 0)} audit + {c['family'].get('probe', 0)} probe, "
                                                          f"{c['n_images']['images']} images"))
            tiles.append(Tile("Fault families", f"{len(FAULT_ORDER)} + clean", "plus clean controls, clean twins, restyled twins"))
        if rd.validation:
            ok = sum(r.passed for r in rd.validation.values())
            tiles.append(Tile("Passed validation", f"{ok}/{len(rd.validation)}", "generated tasks passing every error-level check"))
        if rd.mutation and rd.mutation.get("n_mutants"):
            m = rd.mutation
            tiles.append(Tile("Mutants caught", f"{pct(m.get('catch_rate'))}", f"{m.get('n_caught')} of {m.get('n_mutants')} deliberately corrupted tasks"))
        if rd.repro:
            tiles.append(Tile("Reproducible", "yes" if rd.repro.get("identical") and not rd.repro.get("image_hash_mismatches") else "NO",
                              f"same seed, {rd.repro.get('n_images', '?')} images compared"))
        top = max((r for r in rd.real_models() if r.condition == "image" and norm(r.overall)), key=lambda r: r.acc, default=None)
        if top:
            e = norm(top.overall)
            tiles.append(Tile("Top model accuracy", f"{100 * e['rate']:.0f}%", f"{top.name}, 95% CI {100 * e['ci_low']:.0f}–{100 * e['ci_high']:.0f}%, n={e['n']}"))
        else:
            tiles.append(Tile("Model results", "not yet", "no real model run in this directory"))
        if tiles:
            blocks.append(Tiles(tiles))
        blocks.append(SubHead("Evidence in this run"))
        blocks.append(self.checklist())
        blocks.append(Para("Green means the evidence exists and is shown below; dashed means it has not been produced for this "
                           "run yet. A missing piece is never filled in with an estimate."))
        if not rd.real_models():
            blocks.append(Callout(
                "No real model has been evaluated in this run, so the model sections show the deterministic baselines only. "
                "They are not model results.", title="Read this first", kind="warn"))
        for note in rd.notes:
            blocks.append(Callout(note, title="Loader note", kind="warn"))
        blocks.append(Para("How to read the figures: each one has a short caption saying what is plotted and a box saying what it "
                           "proves. Every figure has a data table underneath, and every interval is a 95% Wilson interval."))
        return Section("summary", "Summary", "Start here", blocks)

    # ------------------------------------------------------------------ problem
    def s_problem(self) -> Section:
        blocks = [
            Para("A dashboard **content-integrity fault** is content that is wrong, missing or inconsistent while the page "
                 "itself loads fine: a KPI that disagrees with the table total, a bar drawn at the wrong height, a panel that "
                 "went blank, a status light with the wrong colour, a legend that points at the wrong series."),
            Para("Why errors matter: an AWS Machine Learning Blog post (2 September 2026) on detecting dashboard "
                 "content failures at scale with Amazon Bedrock reports **802 content-failure instances in 30 days**, **fewer than 1% of them "
                 f"reported by users**, and detection time cut from **up to 72 hours to under 1 hour** ([source]({AWS_URL})). "
                 "Figures are as stated in that post; we did not reproduce its system or data."),
            Para("Why this tests real visual ability: finding such faults means reading printed numbers, estimating a bar "
                 "height against gridlines, comparing the same figure across panels, noticing what is missing, checking a "
                 "colour against a printed rule, and, just as important, saying nothing is wrong when a dashboard is clean."),
        ]
        return Section("problem", "The problem and why errors matter", "Application", blocks)

    def s_represent(self) -> Section:
        real = {
            "value_mismatch": "A stale or mis-joined number: the KPI card, the table total and a chart annotation should show one figure.",
            "label_geometry_mismatch": "A chart that renders with the wrong scale or data: the label says one thing, the bar shows another.",
            "blank_panel": "A failed query or widget: the frame and title render but the content never arrives.",
            "status_threshold_mismatch": "An alert-logic bug: a value breaches the printed rule but the light stays green.",
            "legend_swap": "Series mapped to the wrong colours: the legend and the lines tell different stories.",
            "none": "The normal case. Needed to measure false alarms, which cost real attention.",
        }
        rows = []
        for ft in FAULT_ROWS:
            vd = FAULT_VISUAL_DEPENDENCE.get(FaultType(ft), "mixed")
            rows.append([FAULT_LABELS[ft], real[ft], FAULT_PLAIN[ft], MODALITY_LABELS[vd]])
        blocks: list = [
            Para("Each synthetic dashboard is a typed specification rendered to a 1600 x 1000 image. The faults below are injected "
                 "into the specification by code, so the truth is known exactly. The taxonomy is our own design, inspired by the "
                 "kind of wrong, missing or inconsistent content the AWS post describes; we do not claim it matches AWS's categories."),
            Table(["Fault family", "What it stands for in real dashboards", "What we render", "Evidence needed"], rows,
                  caption="Five fault families and a clean control."),
            Para("The three requirements of the challenge and where this report answers them:"),
            Table(["Requirement", "How the benchmark meets it", "Where to look"], [
                ["Tasks must require visual understanding",
                 "Faults are labelled by evidence type; bar heights, light colours and legend colours cannot be read from printed text. "
                 "A text-layer condition and a question-only condition test this directly.",
                 "Model results: vision versus text-only"],
                ["Enough image evidence to answer",
                 "Every fault record names the evidence panels; validators check they exist, are visible and unambiguous.",
                 "Dataset gallery and Validation"],
                ["A reliable, independent answer check",
                 "Reference answers come from the generation specification; a second code path re-measures bar heights, light colours "
                 "and legend swatches from the rendered pixels and compares the printed text with the renderer's text record (not OCR); "
                 "mutation testing checks the checker.",
                 "Validation"],
            ]),
        ]
        return Section("represent", "How the synthetic dashboards represent the challenge", "Why synthetic works here", blocks)

    # ------------------------------------------------------------------ dataset
    def s_dataset(self) -> Section:
        rd = self.rd
        blocks: list = []
        if not rd.tasks:
            blocks.append(NotRun("Dataset", "No dataset/tasks.jsonl in this run directory.",
                                 "python -m dashguard build --out RUN"))
            return Section("dataset", "Dataset", "What was generated", blocks)
        c = dataset_counts(rd.tasks)
        blocks.append(Para(
            "Every scenario (one seeded dashboard) yields several tasks. The **audit** question asks the model to judge the whole "
            "dashboard. A **clean twin** (same scenario, fault absent) tests whether the model flags only the faulty one "
            "(relevant-change sensitivity). A **restyled twin** (same fault, new theme and font size) tests whether the answer "
            "stays stable under changes that should not matter (irrelevant-change invariance). **Probe** questions test one "
            "visual capability at a time (read a KPI, estimate an unlabelled bar, name a line colour, count status lights)."))
        mf = rd.manifest or {}
        tiles = [Tile("Tasks", str(len(rd.tasks)), f"{c['family'].get('audit', 0)} audit, {c['family'].get('probe', 0)} probe"),
                 Tile("Images", str(c["n_images"]["images"]), "unique rendered dashboards"),
                 Tile("Scenarios", str(c["n_groups"]["groups"]), "base dashboards, each with twins and probes")]
        if mf.get("n_rejected_by_validation") is not None:
            tiles.append(Tile("Rejected", str(mf["n_rejected_by_validation"]), "dropped by validation before shipping"))
        blocks.append(Tiles(tiles))

        # balance figure
        fault_items = [(FAULT_LABELS[k], c["audit_fault"].get(k, 0)) for k in FAULT_ROWS if k in c["audit_fault"]]
        panels = [
            ("Audit tasks by fault family", fault_items),
            ("Tasks by variant", [(k, v) for k, v in c["variant"].items()]),
            ("Tasks by domain", [(k, v) for k, v in c["domain"].items()]),
            ("Tasks by theme", [(k, v) for k, v in c["theme"].items()]),
            ("Tasks by difficulty", [(str(k), v) for k, v in c["difficulty"].items()]),
            ("Tasks by family", [(k, v) for k, v in c["family"].items()]),
        ]
        ch = C.chart_balance(panels, name="dataset_balance")
        tbl = Table(["Panel", "Category", "Tasks"], [[t, a, str(b)] for t, items in panels for a, b in items], num_cols=(2,))
        blocks.append(self.fig(
            ch, "Dataset balance",
            "Task counts along each axis of variation. Clean (no fault) includes the clean twins of faulty scenarios.",
            "The benchmark is spread over fault families, three business domains and four visual themes, with a range of "
            "difficulty, so a model cannot score well by exploiting one fault type, one look or one domain.", tbl))

        # fault x variant table
        by: dict[tuple[str, str], int] = Counter()
        for t in rd.audits:
            by[(truth_fault_type(t) or "?", t.variant)] += 1
        rows = [[FAULT_LABELS[k], str(by[(k, "base")]), str(by[(k, "clean_twin")]), str(by[(k, "restyled")]),
                 str(sum(by[(k, v)] for v in ("base", "clean_twin", "restyled")))] for k in FAULT_ROWS]
        blocks.append(Table(["Audit tasks", "base", "clean twin", "restyled", "total"], rows, num_cols=(1, 2, 3, 4),
                            caption="Audit tasks by fault family and variant."))

        # probes by modality
        pm = probe_type_by_modality(rd.tasks)
        if pm:
            order = [p for p in PROBE_LABELS if p in pm] + sorted(p for p in pm if p not in PROBE_LABELS)
            ch2 = C.chart_stacked([(probe_label(p), pm[p]) for p in order],
                                  [("text", "readable from text"), ("visual", "needs the picture"), ("mixed", "text and picture")],
                                  name="probe_types", pitch=0.32)
            t2 = Table(["Probe type", "Readable from text", "Needs the picture", "Text and picture", "Total"],
                       [[probe_label(p), str(pm[p].get("text", 0)), str(pm[p].get("visual", 0)), str(pm[p].get("mixed", 0)),
                         str(sum(pm[p].values()))] for p in order], num_cols=(1, 2, 3, 4))
            blocks.append(self.fig(
                ch2, "Probe tasks by type and evidence",
                "Probe questions by capability tested, split by whether the answer can be read from printed text, needs the picture, or both.",
                "The probe set mixes text-readable controls (reading a KPI, a table cell) with questions that need geometry or colour "
                "(unlabelled bars, line peaks, status lights), so each capability is measured on its own.", t2))

        # variation axes
        cx = Counter(str(t.meta.get("complexity", "?")) for t in rd.tasks)
        nw = [int(t.meta["n_widgets"]) for t in rd.tasks if "n_widgets" in t.meta]
        blocks.append(Table(["Axis of variation", "Values present in this dataset"], [
            ["Business domain", ", ".join(f"{k} ({v})" for k, v in c["domain"].items())],
            ["Visual theme (palette, contrast)", ", ".join(f"{k} ({v})" for k, v in c["theme"].items())],
            ["Layout complexity", ", ".join(f"{k} ({v})" for k, v in sorted(cx.items()))
             + (f"; {min(nw)} to {max(nw)} panels per dashboard" if nw else "")],
            ["Fault family and location", "five families, panel and element chosen by seed"],
            ["Difficulty (1 easiest)", ", ".join(f"{k} ({v})" for k, v in c["difficulty"].items())],
            ["Question type", f"{len(c['probe_type'])} probe types plus audit"],
        ], caption="Meaningful variation: what changes from task to task."))

        # gallery
        cards = self.gallery_cards()
        if cards:
            blocks.append(SubHead("Example gallery"))
            blocks.append(Para("One example per fault family, a clean control and a few probes. The model sees the plain image and "
                               "the question only; the coloured frames here are for the reader: **red** marks the faulty panel, "
                               "**blue** marks the panels that prove it (or the panel a probe asks about)."))
            blocks.append(Gallery(cards))
            from dashguard.models import AUDIT_QUESTION
            blocks.append(Callout(AUDIT_QUESTION.replace("\n", " "), title="The exact audit question shown to models with every audit image:"))
        return Section("dataset", "Dataset", "What was generated", blocks)

    def pick_examples(self) -> list[Task]:
        rd = self.rd
        def pick(pool: list[Task]) -> Optional[Task]:
            pool = sorted(pool, key=lambda t: (t.difficulty, rd.orig_id(t)))
            return pool[len(pool) // 2] if pool else None
        out: list[Task] = []
        for ft in FAULT_ORDER:
            t = pick([x for x in rd.audits if x.variant == "base" and truth_fault_type(x) == ft])
            if t:
                out.append(t)
        t = pick([x for x in rd.audits if x.variant == "base" and truth_fault_type(x) == "none"]) or \
            pick([x for x in rd.audits if truth_fault_type(x) == "none"])
        if t:
            out.append(t)
        k = 0
        for pt in GALLERY_PROBES:
            if k >= 3:
                break
            t = pick([x for x in rd.probes if x.probe_type == pt])
            if t:
                out.append(t)
                k += 1
        return out

    def thumbnail(self, task: Task) -> str:
        rd = self.rd
        p = rd.image_path(task)
        if p is None:
            return ""
        try:
            im = Image.open(p).convert("RGB")
            meta = rd.meta_for(task)
            boxes: dict[str, list] = {}
            if meta:
                boxes = {w.widget_id: list(w.bbox) for w in meta.widgets}
            draw = ImageDraw.Draw(im)
            def frame(wid: Optional[str], colour: str, width: int):
                if wid and wid in boxes:
                    x0, y0, x1, y1 = boxes[wid]
                    draw.rectangle((x0 - 3, y0 - 3, x1 + 3, y1 + 3), outline=colour, width=width)
            if task.family == "audit" and task.fault is not None:
                for wid in task.fault.evidence_widget_ids:
                    frame(wid, "#257de0", 6)
                frame(task.fault.widget_id, "#ec4647", 8)
            elif task.family == "probe":
                frame(str(task.meta.get("widget_id", "")), "#257de0", 7)
            w = 800
            im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception:  # noqa: BLE001  a damaged image must not break the report
            return ""

    def model_answers(self, task: Task) -> list[tuple[str, str, str]]:
        out = []
        for r in self.rd.real_models():
            if r.condition != "image":
                continue
            s = self.scores(r).get(task.task_id)
            if s is None:
                out.append((r.name, "wrong", "no answer recorded"))
                continue
            c = s.components or {}
            if task.family == "audit":
                if not c.get("answered"):
                    txt = "no usable answer"
                elif c.get("pred_consistent"):
                    txt = "said the dashboard is consistent"
                else:
                    txt = (f"said faulty: {c.get('pred_fault_type')}, panel “{c.get('pred_widget')}”"
                           + (f", element “{c.get('pred_element')}”" if c.get("pred_element") else ""))
            else:
                txt = f"answered {c.get('pred')!r}" if c.get("answered") else "no usable answer"
            out.append((r.name, "correct" if s.correct else "wrong", txt))
        return out

    def gallery_cards(self) -> list[Card]:
        cards = []
        for t in self.pick_examples():
            spec = self.rd.spec_for(t)
            ft = truth_fault_type(t)
            title = (f"{fault_label(ft)}: audit" if t.family == "audit" else f"Probe: {probe_label(t.probe_type)}")
            tags = [f"difficulty {t.difficulty}", str(t.meta.get("domain", "?")), f"{t.meta.get('theme', '?')} theme",
                    f"evidence: {MODALITY_LABELS.get(t.visual_dependence, t.visual_dependence)}"]
            thumb = self.thumbnail(t)
            cards.append(Card(
                title=title, tags=tags, image_uri=thumb,
                image_alt=f"Dashboard image for the example task: {title}", image_rel=f"dataset/{t.image_path}",
                rows=[("Question" if t.family == "probe" else "Question (summary)", describe_question(t)), ("Reference answer", describe_answer(t, spec)),
                      ("Evidence in the image", describe_evidence(t, spec))],
                exact_question="",
                answers=self.model_answers(t)))
        return cards

    # ------------------------------------------------------------------ validation
    def s_validation(self) -> Section:
        rd = self.rd
        blocks: list = [Para(
            "Reference answers are not trusted just because the generator wrote them. A second code path re-measures bar heights, light "
            "colours and legend swatches from the picture and compares the printed text with the renderer's own record (not OCR), "
            "and a mutation test checks that this second path really catches errors.")]
        blocks.append(RawHtml(_LANES_HTML, md=_LANES_MD))

        # per-check pass rates
        if rd.validation:
            stats = validation_check_stats(rd.validation.values())
            order = sorted(stats, key=lambda s: (s["rate"] if s["rate"] is not None else 1.0, s["name"]))
            rows = [(s["name"], s["rate"], f"{s['passed']}/{s['n']}" + (f"  ({s['error']} fail)" if s["error"] else "")
                     + (f"  ({s['warn']} warn)" if s["warn"] else "")) for s in order]
            ch = C.chart_rates(rows, name="validation_checks", alt_prefix="Validation pass rate per check")
            tbl = Table(["Check", "Evaluated", "Passed", "Failed (error)", "Failed (warn)", "Pass rate [95% CI]"],
                        [[s["name"], str(s["n"]), str(s["passed"]), str(s["error"]), str(s["warn"]),
                          f"{100 * s['rate']:.1f}% [{100 * s['ci_low']:.0f}–{100 * s['ci_high']:.0f}]"] for s in stats],
                        num_cols=(1, 2, 3, 4, 5))
            n_all = len(rd.validation)
            n_pass = sum(r.passed for r in rd.validation.values())
            blocks.append(self.fig(
                ch, "Validation checks: pass rate per check",
                f"For each independent check, the share of the {n_all} generated tasks that passed it. Tasks failing an error-level check are rejected.",
                f"{n_pass} of {n_all} generated tasks passed every error-level check; the shipped dataset contains only those. "
                "Checks below 100% show what the validators actually catch.", tbl))
            blocks.append(Para(f"Per-check results cover all {n_all} generated tasks, including those that were rejected. "
                               f"Accepted tasks in the dataset: {len(rd.tasks)}."))
        else:
            blocks.append(NotRun("Per-check validation", "No dataset/validation/*.json reports. The dataset was built without validation "
                                 "(or the validator has not run).", "python -m dashguard build --out RUN"))

        # rejected
        rej = (rd.rejected or {}).get("rejected") or []
        berr = (rd.rejected or {}).get("build_errors") or []
        if rd.rejected is not None:
            blocks.append(SubHead("Rejected tasks"))
            if rej:
                cnt = Counter(f for r in rej for f in (r.get("failed") or ["(no check named)"]))
                blocks.append(Table(["Failed check", "Rejected tasks"], [[k, str(v)] for k, v in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))],
                                    num_cols=(1,), caption=f"{len(rej)} task(s) rejected; counted once per failing check."))
                rows = []
                for r in rej[:15]:
                    rep = rd.validation.get(str(r.get("task_id")))
                    detail = ""
                    if rep:
                        detail = "; ".join(f"{c.name}: {c.detail}" for c in rep.checks if not c.passed and c.severity == "error")[:160]
                    rows.append([str(r.get("task_id")), ", ".join(r.get("failed") or []), detail])
                blocks.append(Table(["Rejected task (pre-opaque id)", "Failed checks", "Detail"], rows,
                                    caption="First 15 rejected tasks." if len(rej) > 15 else "All rejected tasks."))
            else:
                blocks.append(Para("No task was rejected by validation."))
            if berr:
                blocks.append(Callout(f"{len(berr)} scenario(s) failed to build and were skipped (generator errors, not validation).",
                                      title="Build errors", kind="warn"))
        elif rd.validation:
            blocks.append(Para("rejected.json is absent: no task was rejected and no build error occurred."))

        # mutation
        m = rd.mutation
        if m and m.get("n_mutants"):
            blocks.append(SubHead("Mutation testing: does the validator notice corrupted tasks?"))
            n, k = int(m["n_mutants"]), int(m.get("n_caught", 0))
            lo, hi = wilson(k, n)
            by = m.get("by_mutation") or {}
            rows = [(name, (v["caught"] / v["n"]) if v.get("n") else None, f"{v.get('caught', 0)}/{v.get('n', 0)}")
                    for name, v in sorted(by.items(), key=lambda kv: (kv[1].get("caught", 0) / max(kv[1].get("n", 1), 1), kv[0]))]
            surv = m.get("survivors") or []
            if rows:
                ch = C.chart_rates(rows, name="mutation_catch", alt_prefix="Mutation catch rate by kind")
                tbl = Table(["Mutation kind", "Mutants", "Caught", "Survived"],
                            [[nm, str(v.get("n", 0)), str(v.get("caught", 0)), str(v.get("n", 0) - v.get("caught", 0))]
                             for nm, v in sorted(by.items())], num_cols=(1, 2, 3))
                blocks.append(self.fig(
                    ch, "Mutation catch rate by corruption kind",
                    f"Each mutant is a task deliberately corrupted (wrong answer, wrong panel, swapped image, tampered fault record ...). "
                    f"Overall {k} of {n} caught ({100 * k / n:.1f}%, 95% CI {100 * lo:.0f}–{100 * hi:.0f}%).",
                    "The validator is not a rubber stamp: it rejects corrupted tasks of every kind listed. Any survivor below is a "
                    "blind spot we report rather than hide.", tbl))
            else:
                blocks.append(Para(f"Overall {k} of {n} corrupted tasks were caught ({100 * k / n:.1f}%, 95% CI {100 * lo:.0f}–{100 * hi:.0f}%)."))
            if surv:
                blocks.append(Table(["Surviving mutant (not caught)", "Detail"],
                                    [[str(s.get("name", s) if isinstance(s, dict) else s),
                                      str({kk: vv for kk, vv in s.items() if kk != "name"} if isinstance(s, dict) else "")[:200]]
                                     for s in surv[:25]],
                                    caption=f"{len(surv)} survivor(s)" + (" (first 25 shown)." if len(surv) > 25 else ".")))
            else:
                blocks.append(Para("No mutant survived."))
        else:
            blocks.append(NotRun("Mutation testing", "validation_mutation.json not found: no evidence yet that the validator catches corrupted tasks.",
                                 "python -m dashguard mutation --out RUN"))

        # reproducibility
        r = rd.repro
        if r:
            blocks.append(SubHead("Reproducibility"))
            same = bool(r.get("identical")) and not r.get("image_hash_mismatches")
            blocks.append(Table(["Seed", "tasks sha256 (build A)", "tasks sha256 (build B)", "Identical", "Images compared", "Image hash mismatches"],
                                [[str(r.get("seed")), str(r.get("tasks_sha256_a", ""))[:16], str(r.get("tasks_sha256_b", ""))[:16],
                                  "yes" if r.get("identical") else "NO", str(r.get("n_images", "n/a")),
                                  str(r.get("image_hash_mismatches", "n/a"))]]))
            blocks.append(Callout(
                "Two builds from the same seed on this software stack produced identical tasks and identical images (other stacks give the same tasks but slightly different pixels)." if same else
                "Two builds from the same seed differ. The pipeline is NOT reproducible for this run; see the hashes above.",
                title="Result", kind="note" if same else "warn"))
        else:
            blocks.append(NotRun("Seed reproducibility", "repro.json not found: the same-seed rebuild comparison has not been run.",
                                 "python -m dashguard repro --out RUN"))

        # human review
        rs = review_summary(rd.review)
        if rs:
            blocks.append(SubHead("Human review"))
            vs = ", ".join(f"{k}: {v}" for k, v in rs["verdicts"].items()) or "none recorded yet"
            blocks.append(Para(f"A random sample of **{rs['n_rows']}** tasks was exported for manual checking (`human_review/review.csv`). "
                               f"Verdicts recorded: **{rs['n_reviewed']}** of {rs['n_rows']}"
                               + (f" (column `{rs['verdict_column']}`; {vs})." if rs["verdict_column"] else
                                  " (no verdict column recognised; expected a header containing verdict, agree, correct or ok).")))
        else:
            blocks.append(NotRun("Human review", "No human_review/review.csv: no manual check of a sample is part of this run yet.",
                                 "python -m dashguard review-sheet --out RUN --n 60"))
        return Section("validation", "Validation evidence", "Is the answer key right?", blocks)

    # ------------------------------------------------------------------ results
    def s_results(self) -> Section:
        rd = self.rd
        blocks: list = []
        runs = self.lb
        if not rd.runs:
            blocks.append(NotRun("Model results", "No scored runs in results/. Baselines and real models appear here once evaluated.",
                                 "python -m dashguard baselines --out RUN   then   python -m dashguard eval --out RUN --provider <anthropic|openai|gemini|file> --model <id>"))
            return Section("results", "Model results", "Where do models fail?", blocks)
        if not rd.real_models():
            blocks.append(Callout("Only deterministic no-model baselines have been scored. They show the floor a trivial strategy "
                                  "reaches; they are not model results.", title="No real model yet", kind="warn"))
        blocks.append(Para("Scoring is deterministic string and number comparison against the hidden reference answer; no model "
                           "judges another model. An audit answer counts as correct when it flags the fault **and** names the right "
                           "fault class **and** the right panel (a wrong element name is tracked separately). Baselines are no-model "
                           "reference rows."))
        blocks += self.r_leaderboard(runs)
        blocks += self.r_heatmaps(runs)
        blocks += self.r_detection(runs)
        blocks += self.r_behaviour(runs)
        blocks += self.r_errors(runs)
        blocks += self.r_difficulty(runs)
        blocks += self.r_visual()
        return Section("results", "Model results", "Where do models fail?", blocks)

    def _row_labels(self, runs: list[RunEntry]) -> list[str]:
        return [r.label for r in runs]

    def r_leaderboard(self, runs: list[RunEntry]) -> list:
        if not runs:
            return [NotRun("Leaderboard", "No image-condition runs yet.", "python -m dashguard eval --out RUN --provider ... --model ...")]
        labels = self._row_labels(runs)
        def entries(getter):
            return [_rate_e(getter(r)) for r in runs]
        panels = [
            dict(title="All tasks", series=[dict(name="overall", color=C.c("s1"), marker="o", entries=entries(lambda r: r.overall))]),
            dict(title="Audit tasks (whole dashboard)", series=[dict(name="audit", color=C.c("s1"), marker="o", entries=entries(lambda r: r.get("by_family", "audit")))]),
            dict(title="Probe tasks (one capability)", series=[dict(name="probe", color=C.c("s1"), marker="o", entries=entries(lambda r: r.get("by_family", "probe")))]),
        ]
        row_colors = [C.c("gray") if r.is_baseline else C.c("s1") for r in runs]
        ch = C.chart_dotci(panels, labels, "leaderboard", row_colors=row_colors,
                           legend=[("model", "s1", "o"), ("no-model baseline", "gray", "o")], alt_prefix="Accuracy with 95% intervals")
        hdr = ["Run", "Tasks scored", "Overall", "Audit", "Probe", "Detection macro-F1", "Clean false alarms", "Names right panel"]
        rows = []
        for r in runs:
            rows.append([r.label, str(r.get("n_scored", default="n/a")), _cell(r.overall, False),
                         _cell(r.get("by_family", "audit"), False), _cell(r.get("by_family", "probe"), False),
                         pct(r.get("detection", "macro_f1")), _cell(r.get("clean_false_positive_rate"), False),
                         _cell((r.get("localisation") or {}).get("given_detected"), False)])
        tbl = Table(hdr, rows, num_cols=(1, 2, 3, 4, 5, 6, 7),
                    caption="Leaderboard (image condition). Cells: rate [95% Wilson interval]. Models first, no-model baselines as reference rows.",
                    note="Clean false alarms = clean dashboards not answered 'consistent' (lower is better). Names right panel = among faulty "
                         "dashboards the model flagged. Sensitivity, invariance and n per cell are in the data tables below.")
        return [SubHead("Leaderboard"), tbl, self.fig(
            ch, "Accuracy with 95% intervals",
            "Share of tasks answered correctly, with a Wilson 95% interval; models in blue, no-model baselines in gray.",
            "Where an interval does not overlap a baseline's, the model is doing something a trivial strategy cannot; where two "
            "intervals overlap, the data do not separate those two runs.",
            Table(["Run", "All tasks", "Audit", "Probe"],
                  [[r.label, _cell(r.overall), _cell(r.get("by_family", "audit")), _cell(r.get("by_family", "probe"))] for r in runs]))]

    def _heat(self, runs, getter, row_keys, row_label, name, title, shows, proves) -> Optional[Figure]:
        rows_k = [k for k in row_keys if any(getter(r).get(k) for r in runs)]
        if not rows_k:
            return None
        cells = [[(lambda e: ({"rate": e["accuracy"], "n": e["n"]} if e and e.get("n") and e.get("accuracy") is not None else None))(getter(r).get(k))
                  for r in runs] for k in rows_k]
        ch = C.chart_heatmap([row_label(k) for k in rows_k], self._row_labels(runs), cells, name)
        hdr = ["Category"] + self._row_labels(runs)
        tbl = Table(hdr, [[row_label(k)] + [_cell(getter(r).get(k)) for r in runs] for k in rows_k])
        return self.fig(ch, title, shows, proves, tbl)

    def r_heatmaps(self, runs) -> list:
        if not runs:
            return []
        out: list = [SubHead("Where each model succeeds and fails")]
        f = self._heat(runs, lambda r: r.get("by_fault_type", default={}) or {}, FAULT_ROWS, fault_label, "heat_fault_type",
                       "Accuracy by fault family",
                       "Audit accuracy for each fault family; the last row is the clean control (correct = answered 'consistent').",
                       "Fault families are not equally hard: a model strong on printed-number faults can still fail on faults that only "
                       "show in geometry or colour, and the clean row shows whether it over-reports.")
        if f:
            out.append(f)
        allp = [p for p in PROBE_LABELS] + sorted({p for r in runs for p in (r.get("by_probe_type", default={}) or {}) if p not in PROBE_LABELS})
        f = self._heat(runs, lambda r: r.get("by_probe_type", default={}) or {}, allp, probe_label, "heat_probe_type",
                       "Accuracy by probe type",
                       "Accuracy on each single-capability question type.",
                       "Single-skill probes separate reading printed text (usually easy) from estimating geometry and colours (usually harder).")
        if f:
            out.append(f)
        f = self._heat(runs, lambda r: r.get("by_capability", default={}) or {}, list(CAPABILITIES), capability_label, "heat_capability",
                       "Strengths and weaknesses profile by capability",
                       "Accuracy over all tasks tagged with each capability (a task can carry several tags).",
                       "This is the per-model strengths and weaknesses profile: read down a column to see which visual capabilities "
                       "that model has and lacks.")
        if f:
            out.append(f)
        return out

    def r_detection(self, runs) -> list:
        sel = [r for r in runs if (r.get("detection", "n") or 0) > 0]
        if not sel:
            return []
        labels = self._row_labels(sel)
        def e(r, k):
            v = (r.get("detection", "faulty") or {}).get(k)
            return None if v is None else {"rate": v}
        series = [dict(name=nm, color=C.c(col), marker=mk, entries=[e(r, k) for r in sel])
                  for nm, k, col, mk in (("precision", "precision", "s1", "o"), ("recall", "recall", "s2", "s"), ("F1", "f1", "s3", "D"))]
        ch = C.chart_dotci([dict(title="Detecting faulty dashboards (positive class = faulty)", series=series)], labels, "detection_prf",
                           legend=[("precision", "s1", "o"), ("recall", "s2", "s"), ("F1", "s3", "D")],
                           alt_prefix="Detection precision, recall and F1")
        tbl = Table(["Run", "TP", "FP", "FN", "TN", "Precision", "Recall", "F1 (faulty)", "Macro-F1"],
                    [[r.label] + [str(r.get("detection", k)) for k in ("tp", "fp", "fn", "tn")]
                     + [pct((r.get("detection", "faulty") or {}).get(k)) for k in ("precision", "recall", "f1")]
                     + [pct(r.get("detection", "macro_f1"))] for r in sel], num_cols=(1, 2, 3, 4, 5, 6, 7, 8))
        return [SubHead("Detection: is the dashboard faulty at all?"), self.fig(
            ch, "Detection precision, recall and F1",
            "Treating 'faulty' as the positive class on audit tasks: how many flagged dashboards were really faulty (precision), "
            "and how many faulty dashboards were flagged (recall). A missing marker means the measure is undefined (for example precision when nothing was flagged).",
            "High recall with low precision means a model cries wolf; high precision with low recall means it misses faults. "
            "Both are needed for a monitoring tool people will trust.", tbl)]

    def r_behaviour(self, runs) -> list:
        sel = [r for r in runs if (r.get("detection", "n") or 0) > 0]
        if not sel:
            return []
        labels = self._row_labels(sel)
        def pan(title, getter):
            return dict(title=title, series=[dict(name=title, color=C.c("s1"), marker="o", entries=[_rate_e(getter(r)) for r in sel])])
        panels = [
            pan("Clean false alarms\n(lower is better)", lambda r: r.get("clean_false_positive_rate")),
            pan("Names the right panel\n(given detected)", lambda r: (r.get("localisation") or {}).get("given_detected")),
            pan("Relevant-change\nsensitivity", lambda r: r.get("relevant_change_sensitivity")),
            pan("Irrelevant-change\ninvariance", lambda r: r.get("irrelevant_change_invariance")),
        ]
        row_colors = [C.c("gray") if r.is_baseline else C.c("s1") for r in sel]
        ch = C.chart_dotci(panels, labels, "behaviour", row_colors=row_colors, alt_prefix="Behaviour measures with 95% intervals")
        tbl = Table(["Run", "Clean false alarms", "Localisation (given detected)", "Localisation (of all faulty)", "Sensitivity", "Invariance"],
                    [[r.label, _cell(r.get("clean_false_positive_rate")), _cell((r.get("localisation") or {}).get("given_detected")),
                      _cell((r.get("localisation") or {}).get("of_all_faulty")), _cell(r.get("relevant_change_sensitivity")),
                      _cell(r.get("irrelevant_change_invariance"))] for r in sel])
        return [SubHead("Trustworthiness: false alarms, localisation, sensitivity, invariance"), self.fig(
            ch, "False alarms, localisation, sensitivity and invariance",
            "Four behaviours beyond plain accuracy. Sensitivity pairs a faulty dashboard with its clean twin; invariance pairs a "
            "dashboard with a restyled copy that has the same content.",
            "A model that really inspects content flags the faulty dashboard, stays quiet on its clean twin, and gives the same "
            "answer when only the theme changes. Strategies that guess, or key on style, show up as low sensitivity or low invariance.", tbl)]

    def r_errors(self, runs) -> list:
        sel = [r for r in runs if sum((r.get("error_categories", default={}) or {}).values()) > 0]
        if not sel:
            return []
        series = [(k, ERROR_LABELS[k]) for k in ERROR_ORDER]
        rows = [(r.label, dict(r.get("error_categories", default={}))) for r in sel]
        ch = C.chart_stacked(rows, series, "error_categories", normalise=True, total_suffix=" errors", pitch=0.36)
        tbl = Table(["Run", "Errors"] + [ERROR_LABELS[k] for k in ERROR_ORDER],
                    [[r.label, str(sum(r.get("error_categories").values()))] + [str(r.get("error_categories").get(k, 0)) for k in ERROR_ORDER]
                     for r in sel], num_cols=tuple(range(1, 2 + len(ERROR_ORDER))))
        return [SubHead("What kind of mistakes?"), self.fig(
            ch, "Error categories",
            "Every incorrect response falls into exactly one category. Bars are shares of that run's errors; the number at the end is its error count.",
            "The mix of mistakes says what to fix: missed faults mean weak inspection, false alarms mean over-reporting, "
            "wrong panel or class mean the model noticed something but could not pin it down.", tbl)]

    def r_difficulty(self, runs) -> list:
        levels = sorted({k for r in runs for k in (r.get("by_difficulty", default={}) or {})}, key=lambda s: int(s))
        if len(levels) < 2:
            return []
        ents = C.entity_colors([r.entity for r in runs if not r.is_baseline])
        series = []
        for r in runs:
            d = r.get("by_difficulty", default={}) or {}
            series.append(dict(name=r.label, color=C.c("gray") if r.is_baseline else ents[r.entity],
                               emphasis=not r.is_baseline, entries=[_rate_e(d.get(l)) for l in levels]))
        ch = C.chart_lines(levels, series, "difficulty_curve")
        tbl = Table(["Run"] + [f"difficulty {l}" for l in levels], [[r.label] + [_cell((r.get("by_difficulty", default={}) or {}).get(l)) for l in levels] for r in runs])
        return [SubHead("Does accuracy fall as tasks get harder?"), self.fig(
            ch, "Accuracy by task difficulty",
            "Accuracy at each difficulty level (derived from fault visibility, density and capability), with the 95% interval as a shaded band.",
            "If the benchmark difficulty labels mean anything, accuracy should trend down as they rise. Wide bands mean few tasks at that level.", tbl)]

    def r_visual(self) -> list:
        rd = self.rd
        out: list = [SubHead("Do the tasks need vision? Image versus text layer versus question only")]
        out.append(Para("Three conditions run the same questions: **image** (picture plus question), **text layer** (no picture; the dashboard's "
                        "printed text in reading order, an upper bound for what OCR could extract) and **question only** (nothing but the question). "
                        "If faults labelled 'needs the picture' are solved only with the image, the benchmark requires vision."))
        models = rd.real_models()
        by_ent: dict[str, dict[str, RunEntry]] = {}
        for r in models:
            by_ent.setdefault(r.entity, {})[r.condition] = r
        multi = {e: c for e, c in by_ent.items() if "image" in c and len(c) >= 2}
        if not multi:
            have = ", ".join(sorted({f"{r.name} [{r.condition}]" for r in models})) or "none"
            out.append(NotRun("Vision versus text-only", f"Needs the same model run in the image condition and at least one of text_layer / question_only. "
                              f"Real model runs present: {have}.",
                              "python -m dashguard eval --out RUN --provider <p> --model <id> --condition text_layer   (and --condition question_only)"))
            return out
        ents = sorted(multi)
        for key, rows_k, label, name, title, shows, proves in (
            ("by_fault_type", FAULT_ROWS, fault_label, "visual_dependence_fault", "Image versus text layer versus question only, by fault family",
             "Audit accuracy per fault family for each model under each condition, with 95% intervals.",
             "Where the image marker sits clearly right of the text-layer and question-only markers, the fault cannot be found from printed "
             "text or priors alone: those faults require the picture."),
            ("audit_by_visual_dependence", ["text", "mixed", "visual"], lambda k: MODALITY_LABELS.get(k, k), "visual_dependence_label",
             "The same comparison by evidence label",
             "Audit accuracy grouped by the evidence label assigned at generation time (readable from text / text and picture / needs the picture).",
             "Tasks labelled 'needs the picture' should show the largest drop without the image; tasks labelled 'readable from text' should not."),
        ):
            panels = []
            for e in ents:
                conds = multi[e]
                series = []
                for j, cond in enumerate([c for c in CONDITION_ORDER if c in conds]):
                    r = conds[cond]
                    d = r.get(key, default={}) or {}
                    series.append(dict(name=cond, color=C.c(f"s{CONDITION_ORDER.index(cond) + 1}"), marker=C.MARKERS[CONDITION_ORDER.index(cond)],
                                       entries=[_rate_e(d.get(k)) for k in rows_k]))
                panels.append(dict(title=conds["image"].name, series=series))
            ch = C.chart_dotci(panels, [label(k) for k in rows_k], name,
                               legend=[(COND_LABEL[c], f"s{i + 1}", C.MARKERS[i]) for i, c in enumerate(CONDITION_ORDER)],
                               alt_prefix="Accuracy by condition")
            hdr = ["Model", "Category"] + [COND_LABEL[c] for c in CONDITION_ORDER]
            tr = []
            for e in ents:
                for k in rows_k:
                    row = [multi[e]["image"].name, label(k)]
                    for cond in CONDITION_ORDER:
                        r = multi[e].get(cond)
                        row.append(_cell((r.get(key, default={}) or {}).get(k)) if r else "not run")
                    tr.append(row)
            out.append(self.fig(ch, title, shows, proves, Table(hdr, tr)))
        # overall by condition table
        rows = []
        for e in sorted(by_ent):
            for cond in CONDITION_ORDER:
                r = by_ent[e].get(cond)
                if r:
                    rows.append([r.name, COND_LABEL[cond], _cell(r.overall), _cell(r.get("by_family", "audit")), _cell(r.get("by_family", "probe"))])
        out.append(Table(["Model", "Condition", "All tasks", "Audit", "Probe"], rows, num_cols=(2, 3, 4), caption="All conditions run so far (real models)."))
        return out

    # ------------------------------------------------------------------ findings
    def s_findings(self) -> Section:
        fs = generate_findings(self.rd)
        blocks: list = [Para("Every sentence below is generated from the numbers in this run by a fixed template, with its own n and 95% interval. "
                             "When two intervals overlap the sentence says so and claims no difference. Nothing here is hand-written interpretation.")]
        if not fs:
            blocks.append(NotRun("Findings", "Nothing has been validated or evaluated in this run, so there is nothing to report yet.", ""))
        groups: list[str] = []
        for f in fs:
            if f.group not in groups:
                groups.append(f.group)
        for g in groups:
            blocks.append(SubHead(g))
            blocks.append(Bullets([f.text for f in fs if f.group == g]))
        return Section("findings", "Findings", "What the numbers say", blocks)

    # ------------------------------------------------------------------ limits
    def s_limits(self) -> Section:
        top_acc = max((r.acc for r in self.rd.real_models() if r.condition == "image"), default=0.0)
        ceiling = (["**Ceiling effect.** The best image-condition run answers at least 99% of the tasks correctly, so this task set cannot "
                    "separate models that are at or near that level; it can only show where weaker models and the no-image conditions fail."]
                   if top_acc >= 0.99 else [])
        blocks: list = [
            Bullets([
                "**Static synthetic images.** The dashboards are rendered from specifications, not captured from live BI tools. "
                "Real dashboards have more fonts, densities and rendering quirks; synthetic-to-real transfer is not tested here.",
                "**Five fault families plus a clean control.** Staleness, unit and axis-truncation faults are not covered.",
                "**Model variability.** Through the API providers temperature 0 is requested but not always honoured or accepted; through the "
                "Claude Code route (`claude_cli`) temperature cannot be set at all (provider default, recorded as -1). Results are a snapshot at the "
                "run date with one fixed prompt version, one attempt per task and no per-model tuning, so run-to-run variance is not measured and "
                "repeating a run can change a few answers.",
                "**The text layer is an upper bound for text-only OCR.** It contains the exact printed strings in reading order; real OCR would be noisier. "
                "So the measured image-versus-text gap is conservative.",
                "**Sample sizes.** Many cells hold few tasks, so intervals are wide; differences smaller than the intervals are not claimed.",
            ] + ceiling + [
                "**Answer key risk.** The key comes from the generator; independent re-measurement, mutation testing and (when present) human review "
                "reduce, but do not eliminate, the chance of a wrong reference answer.",
                "**Leaky probes are labelled.** When a probe's answer could also be read from printed text elsewhere, it is labelled 'text and picture', not 'needs the picture'.",
            ]),
            SubHead("Reproduce this report"),
            Code(_REPRO),
        ]
        return Section("limits", "Limitations, scope and reproduction", "Honest boundaries", blocks)

    # ------------------------------------------------------------------ declarations
    def s_declarations(self) -> Section:
        rd = self.rd
        rows = []
        for r in rd.runs:
            m = r.meta or {}
            recorded = ""
            resp = rd.run_responses(r)
            if resp:
                first = sorted(resp.values(), key=lambda x: x.task_id)[0]
                recorded = f"{first.temperature:g}"
            req = m.get("temperature_requested", "n/a")
            temp = f"asked {req}" + (f", recorded {recorded}" + (" (provider default)" if recorded == "-1" else "") if recorded else "")
            date = str(m.get("finished_at") or m.get("last_started_at") or "n/a")[:10]
            size = "x".join(map(str, m["image_size"])) if m.get("image_size") else "n/a"
            who = f"{r.model_id} (baseline, no model)" if r.is_baseline else r.model_id
            rows.append([who, r.provider, r.condition, str(m.get("prompt_version", "n/a")), temp, size, date,
                         str(r.get("n_scored", default="n/a"))])
        blocks: list = []
        if rows:
            blocks.append(Table(["Model id", "Provider", "Condition", "Prompt", "Temperature", "Image size", "Run date (UTC)", "Tasks"],
                                rows, num_cols=(7,), caption="Every evaluated run in this report, from run_meta.json and responses.jsonl. "
                                "Provider `file` means answers were collected outside this process and imported."))
        else:
            blocks.append(NotRun("Models used", "No evaluated runs found, so no model is declared yet.", ""))
        v = (rd.manifest or {}).get("versions") or {}
        tools = [["Python", v.get("python", "n/a")], ["matplotlib (rendering, figures)", v.get("matplotlib", "n/a")],
                 ["numpy", v.get("numpy", "n/a")], ["pydantic", v.get("pydantic", "n/a")], ["platform", v.get("platform", "n/a")]]
        blocks.append(Table(["Tool", "Version used for the dataset build"], tools))
        blocks.append(Bullets([
            "**Claude Code was used to develop the pipeline** (generators, renderer, validators, evaluation harness, this report and the demo app).",
            "In the version that produced this report, reference answers, validation and scoring are deterministic code, and question wording "
            "comes from fixed templates; no language model writes or judges reference answers.",
            "Models listed above are the only ones evaluated. Keys are read from environment variables and are never stored in outputs.",
        ]))
        return Section("declarations", "Declarations", "Models and tools", blocks)

    # ------------------------------------------------------------------ mock appendix
    def s_mock(self) -> Section:
        rows = [[r.label, str(r.get("n_scored", default="?")), pct(r.acc)] for r in self.rd.mock_runs]
        box = MockBox("MOCK RUNS: pipeline plumbing check only, not model results", [
            Para("These runs come from a synthetic responder that reads the hidden answers to simulate a model. They exist to check that "
                 "run, score and report plumbing work. They are excluded from every leaderboard, figure and finding above."),
            Table(["Mock run", "Tasks scored", "Overall accuracy (synthetic)"], rows, num_cols=(1, 2)),
        ])
        return Section("appendix-mock", "Appendix: mock runs", "Plumbing only", [box])


_LANES_HTML = """
<div class="lanes">
  <div class="lane"><h4>Generation side: how the answer key is made</h4><ol>
    <li>A seeded scenario defines the dashboard specification: every number, title and colour.</li>
    <li>A fault is injected into the specification by code, which also writes a fault record (which panel, what changed).</li>
    <li>The reference answer is derived from the specification and fault record by deterministic Python.</li></ol></div>
  <div class="lane alt"><h4>Validation side: how it is checked</h4><ol>
    <li>The renderer draws the specification to a PNG and records the text layer and geometry.</li>
    <li>The validator re-checks the answer from that output alone: the renderer's own text record (not OCR), plus measured pixels (bar heights, light colours, line and legend colours).</li>
    <li>It compares with the reference answer. A disagreement rejects the task; mutation testing proves it does.</li></ol></div>
  <div class="joint">Independent of the models under test: evaluated models only ever receive the image and the question (a blind pack); no model writes or judges an answer.</div>
</div>"""
_LANES_MD = ("**Independence.** Generation side: a seeded specification, a code-injected fault with a fault record, and a reference answer derived "
             "by deterministic Python. Validation side: the renderer's text layer (not OCR) and measured pixels are used to re-derive the answer without the "
             "specification's truth, and disagreements reject the task; mutation testing checks the validator. Evaluated models only see the "
             "image and the question.")

_REPRO = """RUN=<this run directory>
python -m dashguard build --out $RUN                 # seeded, deterministic dataset + validation
python -m dashguard mutation --out $RUN              # mutation testing of the validators
python -m dashguard review-sheet --out $RUN --n 60   # human-review sample
python -m dashguard repro --out $RUN                  # rebuild from the manifest and compare hashes
python -m dashguard baselines --out $RUN             # no-model reference rows
python -m dashguard eval --out $RUN --provider <anthropic|openai|gemini|file> --model <id>
python -m dashguard eval --out $RUN --provider <p> --model <id> --condition text_layer
python -m dashguard eval --out $RUN --provider <p> --model <id> --condition question_only
python -m dashguard report --out $RUN                # this report
streamlit run app/streamlit_app.py -- --run $RUN     # interactive browser"""


# --------------------------------------------------------------------------- #
def build_report(run_dir: Any) -> Path:
    """Build ``<run_dir>/report/{index.html, report.md, figures/*.svg}``; returns the index.html path."""
    run_dir = Path(run_dir)
    rd = load_run(run_dir)
    b = Builder(rd)
    doc = b.build()
    out = run_dir / "report"
    figs = out / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    for old in figs.glob("*.svg"):
        old.unlink()
    for f in b.figs:
        (figs / f.filename).write_text(f.chart.standalone(), encoding="utf-8")
    (out / "report.md").write_text(render_md(doc), encoding="utf-8")
    index = out / "index.html"
    index.write_text(render_html(doc), encoding="utf-8")
    return index
