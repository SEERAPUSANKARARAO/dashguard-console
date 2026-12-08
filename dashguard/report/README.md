# dashguard.report

Builds the evaluation report from a run directory and supplies the numbers for the Streamlit demo.

```bash
python3 -m dashguard report --out runs/demo        # or: from dashguard.report import build_report
# -> runs/demo/report/index.html   (open in any browser)
#    runs/demo/report/report.md    (same content, GitHub-flavoured Markdown)
#    runs/demo/report/figures/*.svg
```

`build_report(run_dir) -> Path` returns `<run>/report/index.html`. It never raises on missing or damaged
inputs and never invents a number: a piece of evidence that has not been produced is shown as a
`not run yet` panel with the command that produces it.

## What the page contains

| section | content |
|---|---|
| Summary, problem | tiles, an evidence checklist, the AWS dashboard-failure case with its source link |
| Dataset | balance plots, probe-type plot, fault x variant table, variation axes, **example gallery** (image, question, plain-English reference answer, evidence, model answers when a real run exists) |
| Validation evidence | per-check pass rates, rejected tasks, mutation catch rate and survivors, seed reproducibility, human review, a "why independent" explainer |
| Model results | leaderboard with Wilson intervals, heatmaps by fault, probe and capability, detection P/R/F1, false alarms / localisation / sensitivity / invariance, error mix, difficulty curve, image vs text layer vs question-only |
| Findings | sentences generated from `metrics.json` with n and a 95% CI; ties and interval overlap are stated, not smoothed over |
| Limitations, declarations | scope, reproduction commands, models and prompt versions actually run, tools used (Claude Code developed the pipeline) |

The HTML is one file: inline CSS, inline matplotlib SVG, base64 thumbnails, no JavaScript, no network.
It follows the OS light/dark setting (`data-theme="light|dark"` on `<html>` forces one). Figures use one
categorical hue per model (stable across figures), a one-hue sequential ramp for accuracy, and every
figure has alt text plus a data table or caption with the exact values.

## Integrity rule: mock is never a result

Runs with `is_mock=True` (or listed under `mock_runs`, provider `mock`, label `[MOCK]`) are separated in
`load_run` and never reach a leaderboard, finding or figure. They appear only in the last section, an
amber box titled **MOCK RUNS: pipeline plumbing check only, not model results**. A mock block that is
wrongly listed under `runs` is still treated as mock. `tests/report/test_report_build.py` enforces this
on the HTML, the Markdown and the SVG files.

## Modules

| module | role |
|---|---|
| `build.py` | `build_report`, `Builder` (one method per section) |
| `data.py` | `load_run(run_dir) -> RunData` (tolerant loader), `RunEntry`, dataset and validation statistics |
| `describe.py` | `describe_answer(task, spec=None)`: the hidden answer in plain English; `describe_evidence`, `describe_question`, label dictionaries |
| `findings.py` | `generate_findings(rd)`: templated sentences with n and CI |
| `charts.py` | deterministic themed SVG charts (balance, rates, dot + CI, heatmap, stacked, lines) |
| `doc.py` | block model (`Section`, `Table`, `Figure`, `NotRun`, `MockBox`, ...) rendered to HTML and Markdown |
| `tables.py` | pandas views for the demo app |

## Inputs read (all optional)

```
<run>/dataset/{manifest.json, tasks.jsonl, specs/, render_meta/, images/, validation/, rejected.json}
<run>/results/<provider>__<model>__<condition>/{metrics.json, scores.jsonl, responses.jsonl, run_meta.json}
<run>/validation_mutation.json   <run>/repro.json   <run>/human_review/review.csv
```

`validation/<id>.json` is keyed by the pre-opaque task id (`task.meta["orig_task_id"]`); rejected tasks
have a validation file but no row in `tasks.jsonl`. If a run has `scores.jsonl` but no `metrics.json`,
the metrics are recomputed with `dashguard.eval.metrics.compute_metrics`. The report build only writes
inside `<run>/report/`.

## Determinism

Same run directory, same bytes: SVG ids are salted, fonts are not embedded, no dates or versions are
written, dictionaries are iterated in sorted order. Two builds give identical `index.html`, `report.md`
and figures (tested).

## Tests

`python3 -m pytest tests/report -q` (offline, about 40 s). The fixtures build a tiny real dataset and
write FAKE model runs through the `file` provider; those fake runs exist only in the tests.
