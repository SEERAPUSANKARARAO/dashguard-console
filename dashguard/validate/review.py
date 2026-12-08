"""Human review sheet: a stratified sample of tasks as CSV + readable images + a static HTML page."""
from __future__ import annotations

import csv
import html
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Optional

import numpy as np

from dashguard.models import AUDIT_QUESTION, AnswerKind, AuditTruth, DashboardSpec, FaultType, Task

Item = tuple[Task, DashboardSpec, "object", Path]

REVIEW_COLUMNS = ["task_id", "image_file", "question", "reference_answer", "question_clear(y/n)",
                  "evidence_sufficient(y/n)", "answer_correct(y/n)", "notes"]
CONTEXT_COLUMNS = ["family", "kind", "variant", "difficulty", "visual_dependence"]
_STATE_WORD = {"ok": "green", "warn": "amber", "alert": "red"}


def _n(x: float, d: int = 0) -> str:
    return f"{x:,.{d}f}"


def _titles(spec: DashboardSpec, ids) -> str:
    out = []
    for i in ids or []:
        try:
            out.append(f"'{spec.widget(i).title}'")
        except KeyError:
            pass
    return ", ".join(out)


def audit_sentence(task: Task, spec: DashboardSpec) -> str:
    tr = AuditTruth.model_validate(task.answer.value)
    f, d = task.fault, (task.fault.details if task.fault else {})
    if tr.consistent:
        return "No defect: the dashboard is internally consistent (clean control)."
    head = f"Faulty panel: '{tr.faulty_widget}'"
    ft = tr.fault_type
    if ft is FaultType.VALUE_MISMATCH:
        row = f" (row '{tr.faulty_element}')" if tr.faulty_element else ""
        return (f"{head}{row}. Defect value_mismatch: this panel prints {d.get('shown_text', '?')} but the same metric reads "
                f"{d.get('true_text', '?')} in {_titles(spec, f.evidence_widget_ids if f else [])}.")
    if ft is FaultType.LABEL_GEOMETRY_MISMATCH:
        how = f"printed {_n(d['printed_value'])} but the bar is drawn at about {_n(d['drawn_value'])}"
        return f"{head}, bar '{tr.faulty_element}'. Defect label_geometry_mismatch: {how}."
    if ft is FaultType.BLANK_PANEL:
        return (f"{head} is empty (title only). Defect blank_panel: {_titles(spec, f.evidence_widget_ids if f else [])} "
                "show that the data exists.")
    if ft is FaultType.STATUS_THRESHOLD_MISMATCH:
        return (f"{head}, item '{tr.faulty_element}'. Defect status_threshold_mismatch: value {_n(d['value'], 1)} with the "
                f"printed rule '{d.get('rule_text', '')}' means {_STATE_WORD[d['true_state']]}, but the light is "
                f"{_STATE_WORD[d['drawn_state']]}.")
    if ft is FaultType.LEGEND_SWAP:
        a, b = d.get("swapped_names", ["?", "?"])[:2]
        return (f"{head}. Defect legend_swap: the legend colours of '{a}' and '{b}' are exchanged compared with the "
                "line / end-label colours.")
    return f"{head}. Defect {ft.value}."


def _num(v, tol: float = 0.0) -> str:
    return _n(v, 0 if float(v) == int(v) or tol >= 1 else 2)


def probe_sentence(task: Task) -> str:
    """One plain sentence naming the answer, the object it refers to and (for estimates) the accepted tolerance."""
    a, m, pt, v = task.answer, task.meta, task.probe_type, task.answer.value
    unit = f" {a.unit_hint}" if a.unit_hint else ""
    w = f"'{m['widget_title']}'" if m.get("widget_title") else "the panel"
    tol = a.tolerance_abs or 0.0
    if pt == "read_kpi":
        return f"{_num(v)}{unit}: the main value printed on the KPI card {w} ('{m.get('printed_text', '')}')."
    if pt == "table_lookup":
        return (f"{_num(v)}{unit}: the cell of row '{m.get('row')}', column '{m.get('column')}' in table {w} "
                f"(printed '{m.get('cell_text', '')}').")
    if pt == "table_argmax":
        word = "lowest" if m.get("extreme") == "min" else "highest"
        return f"'{v}' has the {word} '{m.get('column')}' in table {w} (total row ignored)."
    if pt == "table_count_above":
        return (f"{int(v)} row(s) have '{m.get('column')}' greater than {_num(m.get('threshold', 0))} in table {w} "
                "(total row not counted).")
    if pt == "bar_read_value":
        return (f"About {_num(v, tol)}{unit} for the bar '{m.get('category')}' in {w} (accepted within +/- {_num(tol, tol)}; "
                "read from the axis and gridlines).")
    if pt == "bar_argmax":
        word = "shortest" if m.get("extreme") == "min" else "tallest"
        return f"'{v}' has the {word} bar in {w}."
    if pt == "bar_compare":
        return (f"{'True' if v else 'False'}: the bar for '{m.get('a')}' is {'taller' if v else 'not taller'} than the bar "
                f"for '{m.get('b')}' in {w}.")
    if pt == "line_peak":
        word = "lowest" if m.get("extreme") == "min" else "highest"
        return f"'{v}' is the x-axis label where '{m.get('series')}' reaches its {word} value in {w}."
    if pt == "line_value_at":
        return (f"About {_num(v, tol)}{unit} for series '{m.get('series')}' at '{m.get('x_label')}' in {w} "
                f"(accepted within +/- {_num(tol, tol)}).")
    if pt == "line_series_colour":
        return f"The series '{m.get('series')}' in {w} is drawn in {v} (its end label has the same colour)."
    if pt == "status_count":
        return f"{int(v)} light(s) are {m.get('colour', '')} in the status panel {w}."
    if pt == "status_colour_of":
        return f"The light next to '{m.get('item')}' in {w} is {v}."
    return f"{v}{unit}"


def reference_answer(task: Task, spec: DashboardSpec) -> str:
    """Plain-language reference answer of a task (for human reviewers)."""
    return audit_sentence(task, spec) if task.family == "audit" else probe_sentence(task)


def _kind(t: Task) -> str:
    if t.family == "probe":
        return t.probe_type or "probe"
    try:
        return AuditTruth.model_validate(t.answer.value).fault_type.value
    except Exception:  # noqa: BLE001
        return "audit"


def stratified_sample(tasks: list[Task], n: int, seed: int) -> list[int]:
    """Indices of ``n`` tasks, spread evenly over strata (audit fault types incl. clean; probe types)."""
    rng = np.random.default_rng(seed)
    strata: dict[str, list[int]] = defaultdict(list)
    for i, t in enumerate(tasks):
        strata[f"{t.family}:{_kind(t)}"].append(i)
    for k in strata:
        strata[k] = [strata[k][j] for j in rng.permutation(len(strata[k]))]
    keys = sorted(strata)
    # audits are the heart of the benchmark: draw them first, round robin, then probes
    keys.sort(key=lambda k: (not k.startswith("audit"), k))
    picked: list[int] = []
    while len(picked) < min(n, len(tasks)):
        progressed = False
        for k in keys:
            if strata[k] and len(picked) < n:
                picked.append(strata[k].pop())
                progressed = True
        if not progressed:
            break
    return picked


def build_review_sheet(items: list[Item], out_dir: str | Path, n: int, seed: int) -> Path:
    """Write ``review.csv``, ``review_index.html`` and ``images/`` into ``out_dir`` and return the CSV path.

    ``items`` are ``(Task, spec, meta, image_path)``. Sampling is stratified by fault type / probe type and
    deterministic in ``seed``. The reference answer is written in plain English from the fault record / answer.
    """
    out = Path(out_dir)
    (out / "images").mkdir(parents=True, exist_ok=True)
    idx = stratified_sample([it[0] for it in items], n, seed)
    rows: list[dict] = []
    for k, i in enumerate(idx, 1):
        t, spec, _meta, path = items[i]
        fname = f"{k:03d}_{t.family}_{_kind(t)}.png"
        shutil.copyfile(path, out / "images" / fname)
        rows.append({
            "task_id": t.task_id,
            "image_file": f"images/{fname}",
            "question": t.question,
            "reference_answer": reference_answer(t, spec),
            "question_clear(y/n)": "", "evidence_sufficient(y/n)": "", "answer_correct(y/n)": "", "notes": "",
            "family": t.family, "kind": _kind(t), "variant": t.variant, "difficulty": t.difficulty,
            "visual_dependence": t.visual_dependence,
        })
    csv_path = out / "review.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_COLUMNS + CONTEXT_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    _write_html(out / "review_index.html", rows)
    return csv_path


def _write_html(path: Path, rows: list[dict]) -> None:
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>DashGuard Bench: human review</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:24px;max-width:1250px}"
        ".card{border:1px solid #ccd;border-radius:8px;padding:12px;margin:18px 0}"
        "img{max-width:100%;border:1px solid #ddd}.ans{background:#eef6ee;padding:8px;border-radius:6px}"
        ".q{white-space:pre-wrap;background:#f6f6f9;padding:8px;border-radius:6px;font-size:14px}"
        "label{margin-right:18px}textarea{width:100%;height:42px}</style></head><body>",
        f"<h1>Human review sheet ({len(rows)} tasks)</h1>",
        "<p>For each task answer: is the question clear, is the evidence in the image sufficient, is the reference "
        "answer correct. Record the verdict in <code>review.csv</code> (columns y/n and notes); the boxes here are for "
        "quick ticking only.</p>",
    ]
    for r in rows:
        q = r["question"]
        qhtml = ("<details><summary>standard audit prompt (same for every audit task)</summary><div class='q'>"
                 + html.escape(q) + "</div></details>") if q == AUDIT_QUESTION else \
            f"<div class='q'>{html.escape(q)}</div>"
        parts.append(
            f"<div class='card'><h3>{html.escape(r['task_id'])} <small>({html.escape(r['family'])} / {html.escape(r['kind'])}, "
            f"difficulty {r['difficulty']})</small></h3>"
            f"<img src='{html.escape(r['image_file'])}' alt='dashboard'>{qhtml}"
            f"<p class='ans'><b>Reference answer:</b> {html.escape(r['reference_answer'])}</p>"
            "<label><input type='checkbox'> question clear</label>"
            "<label><input type='checkbox'> evidence sufficient</label>"
            "<label><input type='checkbox'> answer correct</label>"
            "<textarea placeholder='notes'></textarea></div>")
    parts.append("</body></html>")
    path.write_text("\n".join(parts), encoding="utf-8")
