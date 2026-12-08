# dashguard.validate: independent validation of DashGuard Bench tasks

This module carries the "Accuracy & Validation" weight. It answers one question for every task the pipeline
produces: **would a careful second implementation, looking only at what a model is shown, arrive at the same
reference answer, and is that answer actually readable from the image?**

```python
from dashguard.validate import validate_task, run_mutation_suite, build_review_sheet, summarize_reports

report = validate_task(task, spec, meta, image_path, fault)    # -> ValidationReport, never raises, ~70 ms
stats  = run_mutation_suite(items, seed=0, workers=8)          # items = [(task, spec, meta, image_path), ...]
sheet  = build_review_sheet(items, out_dir, n=60, seed=1)      # review.csv + images/ + review_index.html
table  = summarize_reports(reports, tasks)                     # per-check / per-fault / per-probe pass rates
```

Extras: `load_items(dataset_dir)`, `validate_dataset(dataset_dir)` (re-validate a built dataset),
`audit_blind_pack(dataset_dir)` (scan the pack handed to evaluated models for leaks), `blind_leaks(task)`.
`pipeline.py` already calls `validate_task(task, spec, meta, png, task.fault)` and drops tasks whose
`passed` is false.

## The independence argument

A validator that calls the generator's own truth functions can only confirm that the generator is
self-consistent. So the re-derivation here is a **second code path with disjoint inputs**:

| What the re-derivation reads | What it never reads |
|---|---|
| the decoded PNG pixels (Pillow + numpy) | `dashguard.tasks` (incl. `tasks.truth`), `dashguard.faults` |
| `RenderMeta.texts` (the printed text, its role and box) | `FaultRecord` details, the spec's `drawn_*` values |
| `RenderMeta` boxes and axis hints, only as *search regions* | the task's stored answer (compared afterwards) |

* The axis is **re-calibrated from the printed tick labels** (gridline row = label box centre minus 0.5, linear
  fit) and cross-checked against the pixels; `meta.axes` is only a hint that is itself checked.
* Bar heights are measured from solid-colour runs; line values from the exact series-colour markers (a hidden
  marker is extrapolated from its two line segments); lights and swatches are classified to the nearest palette
  colour; blank panels from the share of non-background pixels.
* Text-only facts (table lookups, KPI, totals, `value_mismatch`) come from the table / KPI / annotation text.
* Only afterwards is the result **compared** with the spec, the fault record and the stored answer.

Structural guarantee, enforced by `tests/validate/test_independence.py` (AST scan): the five re-derivation modules
(`_img`, `_text`, `_measure`, `_audit`, `_probes`) import only `RenderMeta`/`TextItem` from `dashguard.models`
and the palette table; no module of this package except the attacker `mutate.py` imports `dashguard.faults`;
nothing imports `dashguard.tasks`. The only use of the generator's code is `scenario.check_clean_invariants`,
inside `spec_valid`, which validates the *spec* (a consistency check, not an answer derivation).

## Checks

Every check is isolated: an exception becomes a failed `validator_crash` check and the others still run.
`passed` is true when every `error` check passes (`warn` checks are reported but do not reject).

| Check | Severity | What it establishes |
|---|---|---|
| `spec_valid` | error | The spec has no clean-invariant violations other than the declared fault, and the violations classify to exactly that fault type; undoing the fault from its record gives a spec with zero violations; the record is consistent (widget ids exist, evidence widgets exist, shown/true values match the spec). |
| `image_integrity` | error | PNG decodes, size equals `meta`, sha256 and spec pixel hash match, spec/meta/image share one `spec_id`, not a flat image. |
| `layout_legibility` | error | Every text box is at least 8 px high, has contrast of at least 3:1 against its local background, overlaps no other text by more than 2 px, stays inside its panel (1 px) and inside the canvas. |
| `text_layer_rederivation` | error | Audit tasks: the artifact-only audit finds the declared text-detectable fault (value mismatch: odd printed number vs the consensus of table sum, KPI and annotation; blank panel) at the declared widget/element, finds no other defect, and agrees with the fault record's shown/true values. Text probes (`read_kpi`, `table_lookup`, `table_argmax`, `table_count_above`) re-derive to the stored answer with an unambiguous margin. |
| `pixel_rederivation` | error | Pixel-detectable faults (label/geometry, status threshold, legend swap) are found from pixels at the declared widget/element; bar/line/status probes re-derive from pixels to the stored answer (NUMBER probes within half the tolerance); spec geometry matches pixels (bars within 1.5 px, line points within 2% of the axis, light states, legend and line colours). |
| `evidence_sufficiency` | error | The answer is *readable*: probe targets exist exactly once in the text layer and are measurable (not hidden behind another series), top-2 gaps are at least 12 px (relative 1% for tables, 1.5% margin for counts), the defect is visible (value difference at least 8% relative, label gap at least 30 px and 12% of the axis, swatch distance at least 60), evidence panels are not themselves empty, a clean control has no defect of any kind. |
| `answer_format` | error | Answer kind, value type, options, tolerance, unit hint and `AuditTruth` fields are well formed and consistent with the question; the answer is in the options. |
| `blind_safety` | error | What a model sees (question without the shared audit prompt, options, image path, opaque id) contains no fault name, spec id, variant word (`clean_twin`, `restyle`, ...), answer or task metadata. |
| `meta_consistency` | warn | The renderer's geometry hints agree with the pixels / text layer (they are never trusted, but disagreement is reported). |
| `visual_dependence` | warn | Independent test of the `visual_dependence` label: a `visual` task must not be solvable from the text layer alone; a `text` task must be. |
| `validator_crash` | error | Only present if a check raised; the report is then rejected. |

### Thresholds (all in `checks.T`, `_probes.py`, `_audit.py`; per-tier overrides in `dashguard/tiers.py`)

min text height 8 px; contrast 3:1; text overlap tolerance 2 px; panel tolerance 1 px; value-mismatch
visibility 8% relative; label-geometry detection 6 px, visibility 30 px and 12% of the labelled axis; swatch
distance 60 (RGB); top-2 gap `MIN_GAP_PX = 12`; table relative gap 1%; count-above margin 1.5% of the column
range; pixel NUMBER probes: measured value within 0.5 x tolerance; spec-vs-pixels: 1.5 px for bars, 2% of the
axis for line points. These were set from measurement noise on real renders (bar error <= 0.36% of the axis,
axis fit residual < 0.6 px), not tuned to pass: on legitimate tasks the checks either pass with margin or a real
defect is reported (see below).

## Calibration (false rejections)

`tests/validate/test_calibration.py` generates fresh tasks (3 domains x complexity 2, 3 x every fault type incl.
clean x several seeds x all themes, with clean twins and restyled variants), renders them and validates all of
them; it requires **zero false rejections**. A rejection counts as legitimate only if it is a verified real
dataset defect (the test re-checks the defect from the spec, independently of the validator). Disagreements are
never "fixed" by loosening a check.

Results with the final code (every task freshly generated, each of the 5 fault types and clean controls,
3 domains, complexity 2 and 3, all 4 themes, clean twins and restyled variants):

| Run | Tasks validated | Rejected | False rejections | `validator_crash` |
|---|---|---|---|---|
| test sample (group seeds 880,xxx) | 372 | 1 (real defect, below) | 0 | 0 |
| fresh seeds 3,000,000+ | 930 | 0 | 0 | 0 |
| fresh seeds 5,000,000+ | 1,116 | 0 | 0 | 0 |
| development datasets (seeds 42, 7001, 31337, 99999) | 1,724 | 0 | 0 | 0 |

That is 2,418 fresh tasks with the final code (4,142 including the development datasets), no false rejection, no
crash. The one bug that calibration found in the validator itself (a series whose *non-decisive* marker was hidden
behind another series made every `line_peak` probe unverifiable, seed 3,004,406) was fixed by bounding the hidden
marker from the covering markers (it lies within 12 px of one of them and must not be able to beat the visible
extreme by less than the 12 px margin) rather than by loosening a threshold. Per-check pass rates on the 1,116-task
run: all error checks 1116/1116; `meta_consistency` 1116/1116; `visual_dependence` (warn) 1090/1116.
Throughput: about 70 ms per task (limit 300 ms), deterministic, no hidden state.

## Mutation testing

`run_mutation_suite(items, seed)` corrupts good tasks on purpose and requires `validate_task` to reject the
mutant. Only meaningful mutants are counted (the mutant's answer is wrong, the task is unanswerable or ambiguous,
or the artifacts no longer match the declared truth); inapplicable or equivalent mutants are dropped. Kinds
include: wrong NUMBER / CHOICE / COUNT / BOOL answers, wrong audit widget / element / fault type (also with the
fault record changed consistently), faulty-as-clean and clean-as-faulty, swapped answers, a renamed question,
changed fault record, swapped image (plain and hash-repaired), pixel tampering (plain and hash-repaired: bars,
lights, swatches, line colours, table text), tampered text layer, tampered spec (plain and hash-repaired),
sub-visibility faults, ties for the argmax, duplicate labels, blanked evidence panels, and a missed injected
fault of each type (`missed_fault[...]`). The hash-repaired variants are caught only by the independent
re-derivation, which is the point.

Results (`run_mutation_suite(items, seed, workers=12)`, 30 mutants per cheap kind, 12 per re-render kind):

| Items | Seed | Mutants | Caught | Catch rate | Kinds | Survivors |
|---|---|---|---|---|---|---|
| 1,116 fresh tasks | 1 | 798 | 798 | 100% | 32 | none |
| 930 fresh tasks | 1 | 798 | 798 | 100% | 32 | none |

During development the suite caught 98.5% and then 99.5% of 376 mutants; the survivors (a fault record whose widget
was changed on a value-mismatch probe, a text-layer edit that changed nothing the checks look at) exposed real
gaps that were closed by new record-consistency checks in `spec_valid`, not by relaxing anything. First failing
check of the caught mutants: `spec_valid` 335, `pixel_rederivation` 214, `text_layer_rederivation` 105,
`image_integrity` 60, `layout_legibility` 42, `answer_format` 30, `evidence_sufficiency` 12. A 100% rate means the
suite cannot find a hole with its 32 attacks, not that no hole exists. The result is identical for any `workers`
(each kind has its own random stream). The unit test runs a reduced suite (10 / 4 per kind) to stay inside the
test-time budget and requires at least 95%, at least 12 kinds, no kind below 80%.

## Human review sheet

`build_review_sheet(items, out_dir, n, seed)` writes `review.csv` (columns `task_id, image_file, question,
reference_answer, question_clear(y/n), evidence_sufficient(y/n), answer_correct(y/n), notes` plus
`family, kind, variant, difficulty, visual_dependence`), `images/` and `review_index.html`. The sample is
stratified (all audit fault types and clean controls first, then probe types), deterministic in `seed`, and the
reference answer is written in plain English from the fault record / answer. The y/n columns are left empty for
the human reviewers.

## Real dataset findings

Defects of the generated dataset found by this validator (it reports them; it does not loosen to hide them):

1. **Decisive line marker hidden behind another series** (`line_peak` / `line_value_at`). Seed 880370, fault group
   `blank_panel`, probe `g880370-probe2-line_peak` ("Defects over time by shift", series "Day shift", lowest value at
   W10): the Day marker (42) lies under the Night marker (44), about 3 px away, and the Day line is hidden under the
   Night line for the first ~45 px, so the answer point is not visible. The validator rejects it
   (`pixel_rederivation`, `evidence_sufficiency`). Rate: 1 in 2,418 tasks. Suggested generator fix: skip a
   line probe whose decisive point is within about 12 px of another series' marker.
2. **Margins are tighter than the generator's own numbers suggest.** Real plot areas are 190-330 px high (the
   generator's 8% top-2 guard assumed about 550 px), so `bar_argmax` / `line_peak` gaps get as small as 14-18 px;
   label/geometry gaps are at least 41.7 px, not 60. All still clear the validator thresholds (12 px / 30 px), but
   the margin for a person reading the chart is thin. A guard in pixel terms would be more robust.
3. **`visual_dependence` label slightly overstated.** 14 of 414 `visual`-labelled audit tasks (3.4%) are
   `label_geometry_mismatch` in the "label changed" variant: the printed bar labels no longer add up to the
   annotation total, so a text-only reader can notice the defect (e.g. `g3000333-base-audit`). Warn-only.
4. Markers of different series can cover each other on several line charts (the cause of item 1); the validator
   tolerates a hidden *non-decisive* marker and rejects a hidden *decisive* one.

## Limits (what this does not prove)

* The re-derivation is a second implementation, not a human. It shares the renderer's visual conventions
  (marker shapes, palette, layout roles in `RenderMeta`); a bug that moves both the picture and the text layer
  the same way would not be seen. The human review sheet exists for that gap.
* The text layer is trusted as "what is printed". `meta_consistency` and the pixel checks cross-validate it
  (bars, lights, swatches, line colours and axis labels are measured from pixels), but a tampered text layer
  that matches tampered pixels is outside the threat model.
* Thresholds are calibrated on this generator's themes, fonts and layouts; a new theme or font needs a new
  calibration run.
* Visibility thresholds are conservative proxies for "a human can see it", not a perceptual model.
* `visual_dependence` is checked against a text-only reader built from the same text layer; it can miss clues a
  stronger text-only solver would use.
* Mutation catch rate measures what the suite thinks of; surviving mutants are listed honestly rather than
  hidden.

## Hard tier thresholds (`runs/hard`)

`checks.thresholds_for(task)` returns `T` merged with the `Accept` row of the task's tier (`dashguard.tiers`; tier = `task.meta["tier"]`, missing
or unknown means standard). The standard row equals the literals above, so standard validation is unchanged. The re-derivation modules do not
import the tier table: the thresholds reach `_probes.rederive(..., th)` as a parameter, `_probes.DEFAULT_TH` carries the standard literals and
a test checks they equal the standard table, so `tests/validate/test_independence.py` still passes. A hard task mis-tagged `standard` is only
validated more strictly, never more leniently.

| Check threshold | standard | hard | pixel measurement error |
|---|---|---|---|
| value mismatch relative difference | 0.08 | 0.015 | text, exact |
| label gap (px / share of axis) | 30 / 0.12 | 15 / 0.09 | bar top 0.65 px max |
| legend swatch distance (RGB) | 60 | 60 | end-label ink 11.9 |
| probe top-2 gap (px) | 12 | 9 | line marker 1.39 px max |
| table top-2 relative gap / count margin | 0.01 / 0.015 | 0.005 / 0.01 | text, exact |
| status value margin to thresholds (new check in `evidence_sufficiency`) | not checked | 0.1 | text, exact |

Every hard floor is at least 3x the measurement error (`tiers.accept_floors_ok`, tested) and sits below the generation range, so a generated task
cannot be rejected for being "too subtle" unless the generator broke its own range. The new status-margin check reads the printed value and
the printed rule text (`detect_status` records the margin of every light) and rejects a light whose value is within 0.1 of a threshold.

**Results on `runs/hard`** (151 tasks, 118 images, seed 20261205): 0 rejected. Before the validator learned the tier floors, 28 of the first
199-task development build were rejected by `evidence_sufficiency` under the standard floors; that was expected (subtler faults on purpose), and
the floors above were derived from the measured error, not tuned until the dataset passed. Mutation test `mutation --out runs/hard`: 768/768
caught (100%), 34 kinds. The two hard-only kinds: `status_value_on_threshold` (the printed value of a light is edited onto its threshold in the
text layer, 30/30, caught only by the new margin check) and `probe_gap_below_tier_floor` (the decisive pair of a bar / line probe is re-rendered 2.5% of the
axis apart, 4-8 px, below the hard floor, pair sum preserved so the spec stays consistent, 12/12, caught only by `evidence_sufficiency`). `m_subtle_fault` mutates a hard task by 5% (label) or 1% (value),
below the hard floors. First failing check of the caught mutants: `spec_valid` 336, `pixel_rederivation` 166, `text_layer_rederivation` 85,
`image_integrity` 60, `evidence_sufficiency` 54, `layout_legibility` 37, `answer_format` 30. Measured margins on the hard set: label gap
19.7-24.0 px, value difference 2.1-5.8%, swatch distance 77-83, status margin min 0.2, probe gaps >= 12 px (bar_argmax), 14 (bar_compare),
15.2 (line_peak), 16 (line_value_at).

Tier limit: the tier tag is dataset metadata and is trusted like the rest of the task record. A hard task relabelled "standard" is judged
against the stricter row (safe direction); a standard task relabelled "hard" would be judged against the more lenient hard floors, which is
why the manifest records the tier and `repro` rebuilds with it and compares hashes.
Tests: `tests/validate/test_tier_validation.py` (about 40 s).
