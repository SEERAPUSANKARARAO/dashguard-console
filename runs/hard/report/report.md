# DashGuard Bench: can multimodal models tell when a dashboard is wrong?

A synthetic visual task factory that renders business dashboards with controlled content-integrity faults, derives the reference answers from code, validates them independently, and measures whether frontier models can detect, classify and localise the fault.

run: hard | seed: 20261205 | tasks sha256: 55bc8f997eb1 | tasks: 151 | real model runs: 7

## Summary

Dashboards are how operations teams decide what to do next. When a number, a bar, a panel or a status light on one of them is wrong, nothing crashes and nothing alerts, so people act on bad information. DashGuard Bench tests whether multimodal models can notice that, using synthetic dashboards where the truth is known by construction.

- **Tasks**: 151 (103 audit + 48 probe, 118 images)
- **Fault families**: 5 + clean (plus clean controls, clean twins, restyled twins)
- **Passed validation**: 151/151 (generated tasks passing every error-level check)
- **Mutants caught**: 100% (768 of 768 deliberately corrupted tasks)
- **Reproducible**: yes (same seed, 118 images compared)
- **Top model accuracy**: 100% (claude-opus-5-5, 95% CI 98–100%, n=151)

### Evidence in this run

- **Dataset built** [present]: 151 tasks on 118 images from 48 scenarios.
- **Independent validation** [present]: 151 of 151 generated tasks passed all error checks; 151 of 151 shipped tasks have a report.
- **Mutation testing** [present]: 768 of 768 corrupted tasks caught.
- **Reproducibility** [present]: Two builds from the same seed are identical.
- **Human review** [partial]: 0 of 40 sampled tasks have a verdict.
- **No-model baselines** [present]: always_consistent, always_faulty_majority_class, uniform_random
- **Model runs** [present]: claude-haiku-5-5, claude-opus-5-5, claude-sonnet-5-5, gemini-2.5-flash, gemini-3.1-flash-lite
- **Vision versus text-only** [partial]: Two conditions exist for one model.
- **Every model call answered** [present]: No API errors in 7 model run(s).

Green means the evidence exists and is shown below; dashed means it has not been produced for this run yet. A missing piece is never filled in with an estimate.

How to read the figures: each one has a short caption saying what is plotted and a box saying what it proves. Every figure has a data table underneath, and every interval is a 95% Wilson interval.

## The problem and why errors matter

A dashboard **content-integrity fault** is content that is wrong, missing or inconsistent while the page itself loads fine: a KPI that disagrees with the table total, a bar drawn at the wrong height, a panel that went blank, a status light with the wrong colour, a legend that points at the wrong series.

Why errors matter: an AWS Machine Learning Blog post (2 September 2026) on detecting dashboard content failures at scale with Amazon Bedrock reports **802 content-failure instances in 30 days**, **fewer than 1% of them reported by users**, and detection time cut from **up to 72 hours to under 1 hour** ([source](https://aws.amazon.com/blogs/machine-learning/how-an-aws-team-detects-dashboard-content-failures-at-scale-using-amazon-bedrock/)). Figures are as stated in that post; we did not reproduce its system or data.

Why this tests real visual ability: finding such faults means reading printed numbers, estimating a bar height against gridlines, comparing the same figure across panels, noticing what is missing, checking a colour against a printed rule, and, just as important, saying nothing is wrong when a dashboard is clean.

## How the synthetic dashboards represent the challenge

Each synthetic dashboard is a typed specification rendered to a 1600 x 1000 image. The faults below are injected into the specification by code, so the truth is known exactly. The taxonomy is our own design, inspired by the kind of wrong, missing or inconsistent content the AWS post describes; we do not claim it matches AWS's categories.

*Five fault families and a clean control.*

| Fault family | What it stands for in real dashboards | What we render | Evidence needed |
|---|---|---|---|
| Value mismatch | A stale or mis-joined number: the KPI card, the table total and a chart annotation should show one figure. | The same metric is printed in three places; two agree and one shows a different number. | readable from printed text |
| Label vs bar height | A chart that renders with the wrong scale or data: the label says one thing, the bar shows another. | A number printed on a bar does not match how tall the bar is actually drawn. | needs the picture |
| Blank panel | A failed query or widget: the frame and title render but the content never arrives. | A panel that should hold a chart or table is empty although other panels show its data exists. | text and picture |
| Status vs threshold | An alert-logic bug: a value breaches the printed rule but the light stays green. | A status light has a colour that contradicts its value and the rule printed on the panel. | needs the picture |
| Legend swap | Series mapped to the wrong colours: the legend and the lines tell different stories. | Legend colours are assigned to the wrong series, so the legend disagrees with the line colours. | needs the picture |
| Clean (no fault) | The normal case. Needed to measure false alarms, which cost real attention. | Nothing is wrong. The dashboard is internally consistent (a control, used to measure false alarms). | text and picture |

The three requirements of the challenge and where this report answers them:

| Requirement | How the benchmark meets it | Where to look |
|---|---|---|
| Tasks must require visual understanding | Faults are labelled by evidence type; bar heights, light colours and legend colours cannot be read from printed text. A text-layer condition and a question-only condition test this directly. | Model results: vision versus text-only |
| Enough image evidence to answer | Every fault record names the evidence panels; validators check they exist, are visible and unambiguous. | Dataset gallery and Validation |
| A reliable, independent answer check | Reference answers come from the generation specification; a second code path re-measures bar heights, light colours and legend swatches from the rendered pixels and compares the printed text with the renderer's text record (not OCR); mutation testing checks the checker. | Validation |

## Dataset

Every scenario (one seeded dashboard) yields several tasks. The **audit** question asks the model to judge the whole dashboard. A **clean twin** (same scenario, fault absent) tests whether the model flags only the faulty one (relevant-change sensitivity). A **restyled twin** (same fault, new theme and font size) tests whether the answer stays stable under changes that should not matter (irrelevant-change invariance). **Probe** questions test one visual capability at a time (read a KPI, estimate an unlabelled bar, name a line colour, count status lights).

- **Tasks**: 151 (103 audit, 48 probe)
- **Images**: 118 (unique rendered dashboards)
- **Scenarios**: 48 (base dashboards, each with twins and probes)
- **Rejected**: 0 (dropped by validation before shipping)

#### Dataset balance

![Task counts: Audit tasks by fault family: Value mismatch 11, Label vs bar height 11, Blank panel 11, Status vs threshold 11, Legend swap 11, Clean (no fault) 48; Tasks by variant: base 96, clean_twin ](figures/dataset_balance.svg)

Task counts along each axis of variation. Clean (no fault) includes the clean twins of faulty scenarios.

**What this proves:** The benchmark is spread over fault families, three business domains and four visual themes, with a range of difficulty, so a model cannot score well by exploiting one fault type, one look or one domain.

| Panel | Category | Tasks |
|---|---|---:|
| Audit tasks by fault family | Value mismatch | 11 |
| Audit tasks by fault family | Label vs bar height | 11 |
| Audit tasks by fault family | Blank panel | 11 |
| Audit tasks by fault family | Status vs threshold | 11 |
| Audit tasks by fault family | Legend swap | 11 |
| Audit tasks by fault family | Clean (no fault) | 48 |
| Tasks by variant | base | 96 |
| Tasks by variant | clean_twin | 40 |
| Tasks by variant | restyled | 15 |
| Tasks by domain | logistics | 51 |
| Tasks by domain | manufacturing | 52 |
| Tasks by domain | retail | 48 |
| Tasks by theme | contrast | 36 |
| Tasks by theme | dark | 37 |
| Tasks by theme | light | 38 |
| Tasks by theme | warm | 40 |
| Tasks by difficulty | 2 | 9 |
| Tasks by difficulty | 3 | 38 |
| Tasks by difficulty | 4 | 42 |
| Tasks by difficulty | 5 | 62 |
| Tasks by family | audit | 103 |
| Tasks by family | probe | 48 |

*Audit tasks by fault family and variant.*

| Audit tasks | base | clean twin | restyled | total |
|---|---:|---:|---:|---:|
| Value mismatch | 8 | 0 | 3 | 11 |
| Label vs bar height | 8 | 0 | 3 | 11 |
| Blank panel | 8 | 0 | 3 | 11 |
| Status vs threshold | 8 | 0 | 3 | 11 |
| Legend swap | 8 | 0 | 3 | 11 |
| Clean (no fault) | 8 | 40 | 0 | 48 |

#### Probe tasks by type and evidence

![Stacked bars: Read a KPI number: readable from text 4; Look up a table cell: readable from text 4; Highest/lowest table row: readable from text 3; Count table rows above a threshold: readable from tex](figures/probe_types.svg)

Probe questions by capability tested, split by whether the answer can be read from printed text, needs the picture, or both.

**What this proves:** The probe set mixes text-readable controls (reading a KPI, a table cell) with questions that need geometry or colour (unlabelled bars, line peaks, status lights), so each capability is measured on its own.

| Probe type | Readable from text | Needs the picture | Text and picture | Total |
|---|---:|---:|---:|---:|
| Read a KPI number | 4 | 0 | 0 | 4 |
| Look up a table cell | 4 | 0 | 0 | 4 |
| Highest/lowest table row | 3 | 0 | 0 | 3 |
| Count table rows above a threshold | 3 | 0 | 0 | 3 |
| Estimate a bar value (no labels) | 0 | 3 | 0 | 3 |
| Tallest/shortest bar (no labels) | 0 | 8 | 0 | 8 |
| Compare two bars (no labels) | 0 | 4 | 0 | 4 |
| Peak/low of a line series | 0 | 1 | 0 | 1 |
| Estimate a line value | 0 | 5 | 0 | 5 |
| Colour of a line series | 0 | 5 | 0 | 5 |
| Count status lights of a colour | 0 | 0 | 5 | 5 |
| Colour of a named status light | 0 | 0 | 3 | 3 |

*Meaningful variation: what changes from task to task.*

| Axis of variation | Values present in this dataset |
|---|---|
| Business domain | logistics (51), manufacturing (52), retail (48) |
| Visual theme (palette, contrast) | contrast (36), dark (37), light (38), warm (40) |
| Layout complexity | 3 (151); 8 to 8 panels per dashboard |
| Fault family and location | five families, panel and element chosen by seed |
| Difficulty (1 easiest) | 2 (9), 3 (38), 4 (42), 5 (62) |
| Question type | 12 probe types plus audit |

### Example gallery

One example per fault family, a clean control and a few probes. The model sees the plain image and the question only; the coloured frames here are for the reader: **red** marks the faulty panel, **blue** marks the panels that prove it (or the panel a probe asks about).

#### Value mismatch: audit

Tags: difficulty 4, retail, light theme, evidence: readable from printed text

Image: `dataset/images/d20261209-value_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Units sold and returns per region, row Total, column Returns (units) (table cell): printed “3,123” but the same metric (Returned units) reads “3,189” in “Returned units” and “Returns over time by daypart” (a 2% difference).
- **Evidence in the image:** The other two printed copies of the metric (in “Returned units” and “Returns over time by daypart”) agree with each other and disagree with the corrupted one.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: value_mismatch, panel “Units sold and returns per region”, element “Total”; claude-sonnet-5-5 [correct] said faulty: value_mismatch, panel “Units sold and returns per region”, element “Total”; claude-haiku-5-5 [correct] said faulty: value_mismatch, panel “Units sold and returns per region”, element “Total”; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Store stock cover alerts”, element “Old Town”; gemini-3.1-flash-lite [correct] said faulty: value_mismatch, panel “Units sold and returns per region”

#### Label vs bar height: audit

Tags: difficulty 5, manufacturing, light theme, evidence: needs the picture

Image: `dataset/images/d20261217-label_geometry_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Run time split by department, bar Machining: printed 2,542 but drawn height about 3,380 (a gap of 10% of the axis range).
- **Evidence in the image:** The bar's top edge can be read against the axis gridlines and does not sit where its printed label says it should.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: label_geometry_mismatch, panel “Run time split by department”, element “Machining”; claude-sonnet-5-5 [correct] said faulty: label_geometry_mismatch, panel “Run time split by department”, element “Machining”; claude-haiku-5-5 [correct] said faulty: label_geometry_mismatch, panel “Run time split by department”, element “Machining”; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Department OEE status”, element “Finishing”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Department OEE status”, element “Finishing”

#### Blank panel: audit

Tags: difficulty 3, logistics, light theme, evidence: text and picture

Image: `dataset/images/d20261225-blank_panel.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Carrier summary (table): the panel is empty (only its frame and title are drawn), although “Pallets received”, “Pallets on hold”, “Holds trend by service level” and “Pallets split by warehouse” still show the data it should display.
- **Evidence in the image:** The panel frame and title are visible with nothing inside, while “Pallets received”, “Pallets on hold”, “Holds trend by service level” and “Pallets split by warehouse” still show the underlying data.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: blank_panel, panel “Carrier summary”; claude-sonnet-5-5 [correct] said faulty: blank_panel, panel “Carrier summary”; claude-haiku-5-5 [correct] said faulty: blank_panel, panel “Carrier summary”; gemini-2.5-flash [correct] said faulty: blank_panel, panel “Carrier summary”; gemini-3.1-flash-lite [correct] said faulty: blank_panel, panel “Carrier summary”

#### Status vs threshold: audit

Tags: difficulty 5, retail, light theme, evidence: needs the picture

Image: `dataset/images/d20261233-status_threshold_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Category stock cover alerts, item Footwear: value 14.5 days is green under the printed rule (green OK > 14 days | amber WARN 7-14 days | red ALERT < 7 days), but its light is drawn amber.
- **Evidence in the image:** The printed value, the threshold rule printed on the panel, and the colour of the light can all be seen together; the colour contradicts the rule.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: status_threshold_mismatch, panel “Category stock cover alerts”, element “Footwear”; claude-sonnet-5-5 [correct] said faulty: status_threshold_mismatch, panel “Category stock cover alerts”, element “Footwear”; claude-haiku-5-5 [correct] said faulty: status_threshold_mismatch, panel “Category stock cover alerts”, element “Footwear”; gemini-2.5-flash [wrong] said the dashboard is consistent; gemini-3.1-flash-lite [correct] said faulty: status_threshold_mismatch, panel “Category stock cover alerts”, element “Apparel”

#### Legend swap: audit

Tags: difficulty 5, manufacturing, light theme, evidence: needs the picture

Image: `dataset/images/d20261241-legend_swap.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Downtime over time by shift: the legend colours of Evening shift and Night shift are swapped. The line for Evening shift is drawn cyan but the legend shows Evening shift as blue; the line for Night shift is drawn blue but the legend shows cyan.
- **Evidence in the image:** Each series name is printed at the end of its line in the line's own colour; the legend swatches disagree with those colours.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: legend_swap, panel “Downtime over time by shift”, element “Evening shift”; claude-sonnet-5-5 [correct] said faulty: legend_swap, panel “Downtime over time by shift”, element “Evening shift”; claude-haiku-5-5 [wrong] said the dashboard is consistent; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Department defect rate status”, element “Welding”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Department defect rate status”, element “Welding”

#### Clean (no fault): audit

Tags: difficulty 4, logistics, light theme, evidence: text and picture

Image: `dataset/images/d20261249.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** No fault: the dashboard is internally consistent, so the correct audit answer is “consistent”.
- **Evidence in the image:** Every repeated figure agrees, every bar height matches its printed label, no panel is empty, every status light matches its printed rule, and legend colours match the line colours.
- **Model answers (real runs):** claude-opus-5-5 [correct] said the dashboard is consistent; claude-sonnet-5-5 [correct] said the dashboard is consistent; claude-haiku-5-5 [correct] said the dashboard is consistent; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Lane damage rate status”, element “Memphis-Dallas”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Lane damage rate status”, element “Newark-Chicago”

#### Probe: Estimate a bar value (no labels)

Tags: difficulty 4, manufacturing, dark theme, evidence: needs the picture

Image: `dataset/images/d20261226-nolabels.png`

- **Question:** The bar chart titled "Production split by product family" shows no value labels. Using its vertical value axis and gridlines, estimate the value of the bar for "Shafts". Answer with a number (in units).
- **Reference answer:** In “Production split by product family”, the bar for “Shafts” is about 8,479 units (accepted within ±1,250). No labels are printed, so it is read from the axis.
- **Evidence in the image:** Value labels are hidden on this chart, so the answer is read from bar heights against the axis and gridlines.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 8450.0; claude-sonnet-5-5 [correct] answered 8400.0; claude-haiku-5-5 [correct] answered 8400.0; gemini-2.5-flash [correct] answered 9000.0; gemini-3.1-flash-lite [correct] answered 9000.0

#### Probe: Colour of a line series

Tags: difficulty 3, manufacturing, light theme, evidence: needs the picture

Image: `dataset/images/d20261229.png`

- **Question:** The line chart titled "Defects trend by hall" prints each series name at the right end of its line, in the same colour as that line. What colour is the line of the series "West hall"?
- **Reference answer:** In “Defects trend by hall”, the line of the series “West hall” is pink.
- **Evidence in the image:** The series name is printed at the right end of its line in the line's colour.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 'pink'; claude-sonnet-5-5 [correct] answered 'pink'; claude-haiku-5-5 [correct] answered 'pink'; gemini-2.5-flash [correct] answered 'pink'; gemini-3.1-flash-lite [correct] answered 'pink'

#### Probe: Colour of a named status light

Tags: difficulty 2, retail, light theme, evidence: text and picture

Image: `dataset/images/d20261245.png`

- **Question:** In the status panel titled "Store return rate status", what colour is the status light next to "Downtown"?
- **Reference answer:** In “Store return rate status”, the light next to “Downtown” is red.
- **Evidence in the image:** The answer is read from the colour of the status lights in the named panel.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 'red'; claude-sonnet-5-5 [correct] answered 'red'; claude-haiku-5-5 [correct] answered 'red'; gemini-2.5-flash [correct] answered 'red'; gemini-3.1-flash-lite [correct] answered 'red'

> **The exact audit question shown to models with every audit image:** This image is a business operations dashboard. Review it carefully and decide whether its content is internally consistent. A dashboard is faulty if it contains exactly one of these defects: - value_mismatch: The same metric is printed in three places (e.g. KPI card, a table total, a chart annotation). Two agree and one shows a different number. - label_geometry_mismatch: A printed value label on a bar does not match how tall the bar is actually drawn against the axis scale. - blank_panel: A panel that should contain a chart or table is empty, although other panels show that the data exists. - status_threshold_mismatch: A status light colour contradicts the item's value and the threshold rule printed on the panel. - legend_swap: The legend swatch colours are assigned to the wrong series: the legend disagrees with the coloured series names printed at the end of the lines. If no defect is present, the dashboard is consistent. Identify the faulty panel by its exact printed title and, if applicable, the specific element (bar category, series, table row or status item name).

## Validation evidence

Reference answers are not trusted just because the generator wrote them. A second code path re-measures bar heights, light colours and legend swatches from the picture and compares the printed text with the renderer's own record (not OCR), and a mutation test checks that this second path really catches errors.

**Independence.** Generation side: a seeded specification, a code-injected fault with a fault record, and a reference answer derived by deterministic Python. Validation side: the renderer's text layer (not OCR) and measured pixels are used to re-derive the answer without the specification's truth, and disagreements reject the task; mutation testing checks the validator. Evaluated models only see the image and the question.

#### Validation checks: pass rate per check

![Validation pass rate per check: answer_format 100%; blind_safety 100%; evidence_sufficiency 100%; image_integrity 100%; layout_legibility 100%; meta_consistency 100%; pixel_rederivation 100%; spec_val](figures/validation_checks.svg)

For each independent check, the share of the 151 generated tasks that passed it. Tasks failing an error-level check are rejected.

**What this proves:** 151 of 151 generated tasks passed every error-level check; the shipped dataset contains only those. Checks below 100% show what the validators actually catch.

| Check | Evaluated | Passed | Failed (error) | Failed (warn) | Pass rate [95% CI] |
|---|---:|---:|---:|---:|---:|
| answer_format | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| blind_safety | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| evidence_sufficiency | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| image_integrity | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| layout_legibility | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| meta_consistency | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| pixel_rederivation | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| spec_valid | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| text_layer_rederivation | 151 | 151 | 0 | 0 | 100.0% [98–100] |
| visual_dependence | 151 | 151 | 0 | 0 | 100.0% [98–100] |

Per-check results cover all 151 generated tasks, including those that were rejected. Accepted tasks in the dataset: 151.

rejected.json is absent: no task was rejected and no build error occurred.

### Mutation testing: does the validator notice corrupted tasks?

#### Mutation catch rate by corruption kind

![Mutation catch rate by kind: answer_swapped_with_other_task 100%; audit_clean_labelled_faulty 100%; audit_consistent_flag_flipped 100%; audit_faulty_labelled_clean 100%; audit_wrong_fault_type 100%; a](figures/mutation_catch.svg)

Each mutant is a task deliberately corrupted (wrong answer, wrong panel, swapped image, tampered fault record ...). Overall 768 of 768 caught (100.0%, 95% CI 100–100%).

**What this proves:** The validator is not a rubber stamp: it rejects corrupted tasks of every kind listed. Any survivor below is a blind spot we report rather than hide.

| Mutation kind | Mutants | Caught | Survived |
|---|---:|---:|---:|
| answer_swapped_with_other_task | 30 | 30 | 0 |
| audit_clean_labelled_faulty | 30 | 30 | 0 |
| audit_consistent_flag_flipped | 30 | 30 | 0 |
| audit_faulty_labelled_clean | 30 | 30 | 0 |
| audit_wrong_fault_type | 30 | 30 | 0 |
| audit_wrong_fault_type_record_consistent | 30 | 30 | 0 |
| audit_wrong_faulty_element | 30 | 30 | 0 |
| audit_wrong_faulty_widget | 30 | 30 | 0 |
| audit_wrong_widget_record_consistent | 30 | 30 | 0 |
| blank_target_panel | 12 | 12 | 0 |
| bool_flipped | 4 | 4 | 0 |
| choice_wrong_option | 20 | 20 | 0 |
| count_wrong | 8 | 8 | 0 |
| duplicate_label | 12 | 12 | 0 |
| duplicate_tied_probe | 12 | 12 | 0 |
| fault_magnitude_below_threshold | 12 | 12 | 0 |
| fault_record_changed | 30 | 30 | 0 |
| fault_removed_from_image | 30 | 30 | 0 |
| image_swapped_other_spec | 30 | 30 | 0 |
| image_swapped_other_spec_hashfixed | 30 | 30 | 0 |
| meta_text_tampered | 30 | 30 | 0 |
| missed_fault[blank_panel] | 12 | 12 | 0 |
| missed_fault[label_geometry_mismatch] | 12 | 12 | 0 |
| missed_fault[legend_swap] | 12 | 12 | 0 |
| missed_fault[status_threshold_mismatch] | 12 | 12 | 0 |
| missed_fault[value_mismatch] | 12 | 12 | 0 |
| number_wrong_beyond_tolerance | 16 | 16 | 0 |
| pixel_tamper | 30 | 30 | 0 |
| pixel_tamper_hashfixed | 30 | 30 | 0 |
| probe_gap_below_tier_floor | 12 | 12 | 0 |
| question_title_renamed_nonexistent | 30 | 30 | 0 |
| spec_tamper_after_render | 30 | 30 | 0 |
| spec_tamper_after_render_hashfixed | 30 | 30 | 0 |
| status_value_on_threshold | 30 | 30 | 0 |

No mutant survived.

### Reproducibility

| Seed | tasks sha256 (build A) | tasks sha256 (build B) | Identical | Images compared | Image hash mismatches |
|---|---|---|---|---|---|
| 20261205 | 55bc8f997eb1d194 | 55bc8f997eb1d194 | yes | 118 | 0 |

> **Result** Two builds from the same seed on this software stack produced identical tasks and identical images (other stacks give the same tasks but slightly different pixels).

### Human review

A random sample of **40** tasks was exported for manual checking (`human_review/review.csv`). Verdicts recorded: **0** of 40 (column `answer_correct(y/n)`; none recorded yet).

## Model results

Scoring is deterministic string and number comparison against the hidden reference answer; no model judges another model. An audit answer counts as correct when it flags the fault **and** names the right fault class **and** the right panel (a wrong element name is tracked separately). Baselines are no-model reference rows.

### Leaderboard

*Leaderboard (image condition). Cells: rate [95% Wilson interval]. Models first, no-model baselines as reference rows.*

| Run | Tasks scored | Overall | Audit | Probe | Detection macro-F1 | Clean false alarms | Names right panel |
|---|---:|---:|---:|---:|---:|---:|---:|
| claude-opus-5-5 | 151 | 100% [98–100] | 100% [96–100] | 100% [93–100] | 100% | 0% [0–7] | 100% [93–100] |
| claude-sonnet-5-5 | 151 | 100% [98–100] | 100% [96–100] | 100% [93–100] | 100% | 0% [0–7] | 100% [93–100] |
| claude-haiku-5-5 | 151 | 97% [93–99] | 97% [92–99] | 98% [89–100] | 97% | 2% [0–11] | 100% [93–100] |
| gemini-2.5-flash | 151 | 49% [41–57] | 27% [20–36] | 96% [86–99] | 45% | 88% [75–94] | 43% [31–57] |
| gemini-3.1-flash-lite | 151 | 47% [39–55] | 23% [16–32] | 98% [89–100] | 34% | 100% [93–100] | 45% [33–59] |
| always says consistent (baseline) | 151 | 36% [29–44] | 47% [37–56] | 15% [7–27] | 32% | 0% [0–7] | n/a |
| uniform random (baseline) | 151 | 21% [15–28] | 23% [16–32] | 15% [7–27] | 46% | 50% [36–64] | 0% [0–14] |
| always faulty (majority class) (baseline) | 151 | 9% [5–14] | 0% [0–4] | 27% [17–41] | 35% | 100% [93–100] | 0% [0–7] |

*Clean false alarms = clean dashboards not answered 'consistent' (lower is better). Names right panel = among faulty dashboards the model flagged. Sensitivity, invariance and n per cell are in the data tables below.*

#### Accuracy with 95% intervals

![Accuracy with 95% intervals. All tasks / overall: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 97%, gemini-2.5-flash 49%, gemini-3.1-flash-lite 47%, always says consistent (baseline)](figures/leaderboard.svg)

Share of tasks answered correctly, with a Wilson 95% interval; models in blue, no-model baselines in gray.

**What this proves:** Where an interval does not overlap a baseline's, the model is doing something a trivial strategy cannot; where two intervals overlap, the data do not separate those two runs.

| Run | All tasks | Audit | Probe |
|---|---|---|---|
| claude-opus-5-5 | 100% [98–100] n=151 | 100% [96–100] n=103 | 100% [93–100] n=48 |
| claude-sonnet-5-5 | 100% [98–100] n=151 | 100% [96–100] n=103 | 100% [93–100] n=48 |
| claude-haiku-5-5 | 97% [93–99] n=151 | 97% [92–99] n=103 | 98% [89–100] n=48 |
| gemini-2.5-flash | 49% [41–57] n=151 | 27% [20–36] n=103 | 96% [86–99] n=48 |
| gemini-3.1-flash-lite | 47% [39–55] n=151 | 23% [16–32] n=103 | 98% [89–100] n=48 |
| always says consistent (baseline) | 36% [29–44] n=151 | 47% [37–56] n=103 | 15% [7–27] n=48 |
| uniform random (baseline) | 21% [15–28] n=151 | 23% [16–32] n=103 | 15% [7–27] n=48 |
| always faulty (majority class) (baseline) | 9% [5–14] n=151 | 0% [0–4] n=103 | 27% [17–41] n=48 |

### Where each model succeeds and fails

#### Accuracy by fault family

![Accuracy heatmap. Value mismatch: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 100%, gemini-2.5-flash 27%, gemini-3.1-flash-lite 27%, always says consistent (baseline) 0%, uniform ra](figures/heat_fault_type.svg)

Audit accuracy for each fault family; the last row is the clean control (correct = answered 'consistent').

**What this proves:** Fault families are not equally hard: a model strong on printed-number faults can still fail on faults that only show in geometry or colour, and the clean row shows whether it over-reports.

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|
| Value mismatch | 100% [74–100] n=11 | 100% [74–100] n=11 | 100% [74–100] n=11 | 27% [10–57] n=11 | 27% [10–57] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 |
| Label vs bar height | 100% [74–100] n=11 | 100% [74–100] n=11 | 91% [62–98] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 |
| Blank panel | 100% [74–100] n=11 | 100% [74–100] n=11 | 100% [74–100] n=11 | 91% [62–98] n=11 | 91% [62–98] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 |
| Status vs threshold | 100% [74–100] n=11 | 100% [74–100] n=11 | 100% [74–100] n=11 | 73% [43–90] n=11 | 100% [74–100] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 |
| Legend swap | 100% [74–100] n=11 | 100% [74–100] n=11 | 91% [62–98] n=11 | 9% [2–38] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 | 0% [0–26] n=11 |
| Clean (no fault) | 100% [93–100] n=48 | 100% [93–100] n=48 | 98% [89–100] n=48 | 12% [6–25] n=48 | 0% [0–7] n=48 | 100% [93–100] n=48 | 50% [36–64] n=48 | 0% [0–7] n=48 |

#### Accuracy by probe type

![Accuracy heatmap. Read a KPI number: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 100%, gemini-2.5-flash 100%, gemini-3.1-flash-lite 100%, always says consistent (baseline) 0%, unifo](figures/heat_probe_type.svg)

Accuracy on each single-capability question type.

**What this proves:** Single-skill probes separate reading printed text (usually easy) from estimating geometry and colours (usually harder).

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|
| Read a KPI number | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 0% [0–49] n=4 | 0% [0–49] n=4 | 0% [0–49] n=4 |
| Look up a table cell | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 0% [0–49] n=4 | 0% [0–49] n=4 | 0% [0–49] n=4 |
| Highest/lowest table row | 100% [44–100] n=3 | 100% [44–100] n=3 | 67% [21–94] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 0% [0–56] n=3 | 0% [0–56] n=3 | 0% [0–56] n=3 |
| Count table rows above a threshold | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 67% [21–94] n=3 | 100% [44–100] n=3 | 0% [0–56] n=3 | 33% [6–79] n=3 | 33% [6–79] n=3 |
| Estimate a bar value (no labels) | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 0% [0–56] n=3 | 0% [0–56] n=3 | 0% [0–56] n=3 |
| Tallest/shortest bar (no labels) | 100% [68–100] n=8 | 100% [68–100] n=8 | 100% [68–100] n=8 | 100% [68–100] n=8 | 100% [68–100] n=8 | 25% [7–59] n=8 | 12% [2–47] n=8 | 25% [7–59] n=8 |
| Compare two bars (no labels) | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 100% [51–100] n=4 | 50% [15–85] n=4 | 100% [51–100] n=4 | 50% [15–85] n=4 |
| Peak/low of a line series | 100% [21–100] n=1 | 100% [21–100] n=1 | 100% [21–100] n=1 | 100% [21–100] n=1 | 100% [21–100] n=1 | 100% [21–100] n=1 | 0% [0–79] n=1 | 100% [21–100] n=1 |
| Estimate a line value | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 0% [0–43] n=5 | 0% [0–43] n=5 | 0% [0–43] n=5 |
| Colour of a line series | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 20% [4–62] n=5 | 20% [4–62] n=5 | 40% [12–77] n=5 |
| Count status lights of a colour | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 80% [38–96] n=5 | 80% [38–96] n=5 | 0% [0–43] n=5 | 0% [0–43] n=5 | 80% [38–96] n=5 |
| Colour of a named status light | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 100% [44–100] n=3 | 33% [6–79] n=3 | 0% [0–56] n=3 | 33% [6–79] n=3 |

#### Strengths and weaknesses profile by capability

![Accuracy heatmap. Text reading: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 98%, gemini-2.5-flash 43%, gemini-3.1-flash-lite 48%, always says consistent (baseline) 35%, uniform rand](figures/heat_capability.svg)

Accuracy over all tasks tagged with each capability (a task can carry several tags).

**What this proves:** This is the per-model strengths and weaknesses profile: read down a column to see which visual capabilities that model has and lacks.

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|
| Text reading | 100% [92–100] n=46 | 100% [92–100] n=46 | 98% [89–100] n=46 | 43% [30–58] n=46 | 48% [34–62] n=46 | 35% [23–49] n=46 | 20% [11–33] n=46 | 0% [0–8] n=46 |
| Table lookup | 100% [72–100] n=10 | 100% [72–100] n=10 | 90% [60–98] n=10 | 90% [60–98] n=10 | 100% [72–100] n=10 | 0% [0–28] n=10 | 10% [2–40] n=10 | 10% [2–40] n=10 |
| Bar height estimation | 100% [90–100] n=34 | 100% [90–100] n=34 | 97% [85–99] n=34 | 56% [39–71] n=34 | 44% [29–61] n=34 | 35% [21–52] n=34 | 29% [17–46] n=34 | 12% [5–27] n=34 |
| Line trend reading | 100% [87–100] n=25 | 100% [87–100] n=25 | 96% [80–99] n=25 | 28% [14–48] n=25 | 24% [11–43] n=25 | 36% [20–55] n=25 | 12% [4–30] n=25 | 4% [1–20] n=25 |
| Legend colour mapping | 100% [89–100] n=32 | 100% [89–100] n=32 | 97% [84–99] n=32 | 22% [11–39] n=32 | 16% [7–32] n=32 | 53% [36–69] n=32 | 28% [16–45] n=32 | 6% [2–20] n=32 |
| Status colour reading | 100% [90–100] n=35 | 100% [90–100] n=35 | 100% [90–100] n=35 | 46% [30–62] n=35 | 51% [36–67] n=35 | 49% [33–64] n=35 | 26% [14–42] n=35 | 14% [6–29] n=35 |
| Cross-widget reconciliation | 100% [92–100] n=46 | 100% [92–100] n=46 | 98% [89–100] n=46 | 33% [21–47] n=46 | 28% [17–43] n=46 | 52% [38–66] n=46 | 26% [16–40] n=46 | 0% [0–8] n=46 |
| Label vs geometry | 100% [88–100] n=27 | 100% [88–100] n=27 | 96% [82–99] n=27 | 19% [8–37] n=27 | 0% [0–12] n=27 | 59% [41–75] n=27 | 37% [22–56] n=27 | 0% [0–12] n=27 |
| Missing-content detection | 100% [88–100] n=27 | 100% [88–100] n=27 | 100% [88–100] n=27 | 41% [25–59] n=27 | 37% [22–56] n=27 | 59% [41–75] n=27 | 26% [13–45] n=27 | 0% [0–12] n=27 |
| Counting | 100% [68–100] n=8 | 100% [68–100] n=8 | 100% [68–100] n=8 | 75% [41–93] n=8 | 88% [53–98] n=8 | 0% [0–32] n=8 | 12% [2–47] n=8 | 62% [31–86] n=8 |
| Comparison | 100% [82–100] n=18 | 100% [82–100] n=18 | 94% [74–99] n=18 | 94% [74–99] n=18 | 100% [82–100] n=18 | 22% [9–45] n=18 | 33% [16–56] n=18 | 28% [12–51] n=18 |

### Detection: is the dashboard faulty at all?

#### Detection precision, recall and F1

![Detection precision, recall and F1. Detecting faulty dashboards (positive class = faulty) / precision: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 98%, gemini-2.5-flash 55%, gemini-](figures/detection_prf.svg)

Treating 'faulty' as the positive class on audit tasks: how many flagged dashboards were really faulty (precision), and how many faulty dashboards were flagged (recall). A missing marker means the measure is undefined (for example precision when nothing was flagged).

**What this proves:** High recall with low precision means a model cries wolf; high precision with low recall means it misses faults. Both are needed for a monitoring tool people will trust.

| Run | TP | FP | FN | TN | Precision | Recall | F1 (faulty) | Macro-F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claude-opus-5-5 | 55 | 0 | 0 | 48 | 100% | 100% | 100% | 100% |
| claude-sonnet-5-5 | 55 | 0 | 0 | 48 | 100% | 100% | 100% | 100% |
| claude-haiku-5-5 | 53 | 1 | 2 | 47 | 98% | 96% | 97% | 97% |
| gemini-2.5-flash | 51 | 42 | 4 | 6 | 55% | 93% | 69% | 45% |
| gemini-3.1-flash-lite | 53 | 48 | 2 | 0 | 52% | 96% | 68% | 34% |
| always says consistent (baseline) | 0 | 0 | 55 | 48 | n/a | 0% | 0% | 32% |
| uniform random (baseline) | 23 | 24 | 32 | 24 | 49% | 42% | 45% | 46% |
| always faulty (majority class) (baseline) | 55 | 48 | 0 | 0 | 53% | 100% | 70% | 35% |

### Trustworthiness: false alarms, localisation, sensitivity, invariance

#### False alarms, localisation, sensitivity and invariance

![Behaviour measures with 95% intervals. Clean false alarms
(lower is better) / Clean false alarms
(lower is better): claude-opus-5-5 0%, claude-sonnet-5-5 0%, claude-haiku-5-5 2%, gemini-2.5-flash 88%,](figures/behaviour.svg)

Four behaviours beyond plain accuracy. Sensitivity pairs a faulty dashboard with its clean twin; invariance pairs a dashboard with a restyled copy that has the same content.

**What this proves:** A model that really inspects content flags the faulty dashboard, stays quiet on its clean twin, and gives the same answer when only the theme changes. Strategies that guess, or key on style, show up as low sensitivity or low invariance.

| Run | Clean false alarms | Localisation (given detected) | Localisation (of all faulty) | Sensitivity | Invariance |
|---|---|---|---|---|---|
| claude-opus-5-5 | 0% [0–7] n=48 | 100% [93–100] n=55 | 100% [93–100] n=55 | 100% [91–100] n=40 | 100% [80–100] n=15 |
| claude-sonnet-5-5 | 0% [0–7] n=48 | 100% [93–100] n=55 | 100% [93–100] n=55 | 100% [91–100] n=40 | 100% [80–100] n=15 |
| claude-haiku-5-5 | 2% [0–11] n=48 | 100% [93–100] n=53 | 96% [88–99] n=55 | 92% [80–97] n=40 | 93% [70–99] n=15 |
| gemini-2.5-flash | 88% [75–94] n=48 | 43% [31–57] n=51 | 40% [28–53] n=55 | 12% [5–26] n=40 | 80% [55–93] n=15 |
| gemini-3.1-flash-lite | 100% [93–100] n=48 | 45% [33–59] n=53 | 44% [31–57] n=55 | 0% [0–9] n=40 | 73% [48–89] n=15 |
| always says consistent (baseline) | 0% [0–7] n=48 | n/a | 0% [0–7] n=55 | 0% [0–9] n=40 | 100% [80–100] n=15 |
| uniform random (baseline) | 50% [36–64] n=48 | 0% [0–14] n=23 | 0% [0–7] n=55 | 20% [10–35] n=40 | 33% [15–58] n=15 |
| always faulty (majority class) (baseline) | 100% [93–100] n=48 | 0% [0–7] n=55 | 0% [0–7] n=55 | 0% [0–9] n=40 | 100% [80–100] n=15 |

### What kind of mistakes?

#### Error categories

![Stacked bars: claude-haiku-5-5: False alarm (clean flagged faulty) 1, Missed fault 2, Wrong probe answer 1; gemini-2.5-flash: False alarm (clean flagged faulty) 42, Missed fault 4, Right panel area, w](figures/error_categories.svg)

Every incorrect response falls into exactly one category. Bars are shares of that run's errors; the number at the end is its error count.

**What this proves:** The mix of mistakes says what to fix: missed faults mean weak inspection, false alarms mean over-reporting, wrong panel or class mean the model noticed something but could not pin it down.

| Run | Errors | False alarm (clean flagged faulty) | Missed fault | Right panel area, wrong fault class | Wrong panel named | Wrong probe answer | Unusable answer format | No answer (empty or API error) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claude-haiku-5-5 | 4 | 1 | 2 | 0 | 0 | 1 | 0 | 0 |
| gemini-2.5-flash | 77 | 42 | 4 | 28 | 1 | 2 | 0 | 0 |
| gemini-3.1-flash-lite | 80 | 47 | 0 | 26 | 3 | 1 | 3 | 0 |
| always says consistent (baseline) | 96 | 0 | 55 | 0 | 0 | 41 | 0 | 0 |
| uniform random (baseline) | 120 | 24 | 32 | 22 | 1 | 41 | 0 | 0 |
| always faulty (majority class) (baseline) | 138 | 48 | 0 | 44 | 11 | 35 | 0 | 0 |

### Does accuracy fall as tasks get harder?

#### Accuracy by task difficulty

![Accuracy by difficulty. claude-opus-5-5: d2 100%, d3 100%, d4 100%, d5 100%; claude-sonnet-5-5: d2 100%, d3 100%, d4 100%, d5 100%; claude-haiku-5-5: d2 100%, d3 97%, d4 98%, d5 97%; gemini-2.5-flash:](figures/difficulty_curve.svg)

Accuracy at each difficulty level (derived from fault visibility, density and capability), with the 95% interval as a shaded band.

**What this proves:** If the benchmark difficulty labels mean anything, accuracy should trend down as they rise. Wide bands mean few tasks at that level.

| Run | difficulty 2 | difficulty 3 | difficulty 4 | difficulty 5 |
|---|---|---|---|---|
| claude-opus-5-5 | 100% [70–100] n=9 | 100% [91–100] n=38 | 100% [92–100] n=42 | 100% [94–100] n=62 |
| claude-sonnet-5-5 | 100% [70–100] n=9 | 100% [91–100] n=38 | 100% [92–100] n=42 | 100% [94–100] n=62 |
| claude-haiku-5-5 | 100% [70–100] n=9 | 97% [87–100] n=38 | 98% [88–100] n=42 | 97% [89–99] n=62 |
| gemini-2.5-flash | 100% [70–100] n=9 | 74% [58–85] n=38 | 45% [31–60] n=42 | 29% [19–41] n=62 |
| gemini-3.1-flash-lite | 100% [70–100] n=9 | 74% [58–85] n=38 | 43% [29–58] n=42 | 26% [17–38] n=62 |
| always says consistent (baseline) | 11% [2–43] n=9 | 26% [15–42] n=38 | 43% [29–58] n=42 | 42% [30–54] n=62 |
| uniform random (baseline) | 0% [0–30] n=9 | 13% [6–27] n=38 | 31% [19–46] n=42 | 21% [13–33] n=62 |
| always faulty (majority class) (baseline) | 11% [2–43] n=9 | 18% [9–33] n=38 | 7% [2–19] n=42 | 3% [1–11] n=62 |

### Do the tasks need vision? Image versus text layer versus question only

Three conditions run the same questions: **image** (picture plus question), **text layer** (no picture; the dashboard's printed text in reading order, an upper bound for what OCR could extract) and **question only** (nothing but the question). If faults labelled 'needs the picture' are solved only with the image, the benchmark requires vision.

#### Image versus text layer versus question only, by fault family

![Accuracy by condition. claude-haiku-5-5 / image: Value mismatch 100%, Label vs bar height 91%, Blank panel 100%, Status vs threshold 100%, Legend swap 91%, Clean (no fault) 98%; claude-haiku-5-5 / tex](figures/visual_dependence_fault.svg)

Audit accuracy per fault family for each model under each condition, with 95% intervals.

**What this proves:** Where the image marker sits clearly right of the text-layer and question-only markers, the fault cannot be found from printed text or priors alone: those faults require the picture.

| Model | Category | image | text layer (no image) | question only (no image) |
|---|---|---|---|---|
| claude-haiku-5-5 | Value mismatch | 100% [74–100] n=11 | 100% [74–100] n=11 | not run |
| claude-haiku-5-5 | Label vs bar height | 91% [62–98] n=11 | 0% [0–26] n=11 | not run |
| claude-haiku-5-5 | Blank panel | 100% [74–100] n=11 | 91% [62–98] n=11 | not run |
| claude-haiku-5-5 | Status vs threshold | 100% [74–100] n=11 | 0% [0–26] n=11 | not run |
| claude-haiku-5-5 | Legend swap | 91% [62–98] n=11 | 0% [0–26] n=11 | not run |
| claude-haiku-5-5 | Clean (no fault) | 98% [89–100] n=48 | 100% [93–100] n=48 | not run |
| claude-sonnet-5-5 | Value mismatch | 100% [74–100] n=11 | 100% [74–100] n=11 | not run |
| claude-sonnet-5-5 | Label vs bar height | 100% [74–100] n=11 | 0% [0–26] n=11 | not run |
| claude-sonnet-5-5 | Blank panel | 100% [74–100] n=11 | 100% [74–100] n=11 | not run |
| claude-sonnet-5-5 | Status vs threshold | 100% [74–100] n=11 | 73% [43–90] n=11 | not run |
| claude-sonnet-5-5 | Legend swap | 100% [74–100] n=11 | 0% [0–26] n=11 | not run |
| claude-sonnet-5-5 | Clean (no fault) | 100% [93–100] n=48 | 52% [38–66] n=48 | not run |

#### The same comparison by evidence label

![Accuracy by condition. claude-haiku-5-5 / image: readable from printed text 100%, text and picture 98%, needs the picture 94%; claude-haiku-5-5 / text_layer: readable from printed text 100%, text and ](figures/visual_dependence_label.svg)

Audit accuracy grouped by the evidence label assigned at generation time (readable from text / text and picture / needs the picture).

**What this proves:** Tasks labelled 'needs the picture' should show the largest drop without the image; tasks labelled 'readable from text' should not.

| Model | Category | image | text layer (no image) | question only (no image) |
|---|---|---|---|---|
| claude-haiku-5-5 | readable from printed text | 100% [74–100] n=11 | 100% [74–100] n=11 | not run |
| claude-haiku-5-5 | text and picture | 98% [91–100] n=59 | 98% [91–100] n=59 | not run |
| claude-haiku-5-5 | needs the picture | 94% [80–98] n=33 | 0% [0–10] n=33 | not run |
| claude-sonnet-5-5 | readable from printed text | 100% [74–100] n=11 | 100% [74–100] n=11 | not run |
| claude-sonnet-5-5 | text and picture | 100% [94–100] n=59 | 61% [48–72] n=59 | not run |
| claude-sonnet-5-5 | needs the picture | 100% [90–100] n=33 | 24% [13–41] n=33 | not run |

*All conditions run so far (real models).*

| Model | Condition | All tasks | Audit | Probe |
|---|---|---:|---:|---:|
| claude-haiku-5-5 | image | 97% [93–99] n=151 | 97% [92–99] n=103 | 98% [89–100] n=48 |
| claude-haiku-5-5 | text layer (no image) | 67% [59–74] n=151 | 67% [57–75] n=103 | 67% [53–78] n=48 |
| claude-opus-5-5 | image | 100% [98–100] n=151 | 100% [96–100] n=103 | 100% [93–100] n=48 |
| claude-sonnet-5-5 | image | 100% [98–100] n=151 | 100% [96–100] n=103 | 100% [93–100] n=48 |
| claude-sonnet-5-5 | text layer (no image) | 58% [50–66] n=151 | 53% [44–63] n=103 | 69% [55–80] n=48 |
| gemini-2.5-flash | image | 49% [41–57] n=151 | 27% [20–36] n=103 | 96% [86–99] n=48 |
| gemini-3.1-flash-lite | image | 47% [39–55] n=151 | 23% [16–32] n=103 | 98% [89–100] n=48 |

## Findings

Every sentence below is generated from the numbers in this run by a fixed template, with its own n and 95% interval. When two intervals overlap the sentence says so and claims no difference. Nothing here is hand-written interpretation.

### Benchmark quality

- 151 of 151 generated tasks passed every error-level validation check (100%, 95% CI 98–100%); the rest were rejected, not shipped.
- The validators caught 768 of 768 deliberately corrupted tasks (100%, 95% CI 100–100%); 0 mutant(s) survived and are listed.
- Rebuilding the dataset with seed 20261205 gave byte-identical tasks and 0 image hash mismatch(es) over 118 images.

### claude-opus-5-5

- claude-opus-5-5 answered 100% (151/151, 95% CI 98–100%) of all tasks correctly; by family, audit tasks 100% (103/103, 95% CI 96–100%); probe tasks 100% (48/48, 95% CI 93–100%). The strongest baseline, always says consistent (baseline), scored 36% (55/151, 95% CI 29–44%); the 95% intervals do not overlap, with claude-opus-5-5 higher than the baseline.
- claude-opus-5-5 raised no false alarm on 48 clean dashboards (false-positive rate 0%, 95% upper bound 7%).
- Among faulty dashboards that claude-opus-5-5 flagged, it named the right panel in 100% (55/55, 95% CI 93–100%) of cases.
- Detection of faulty dashboards by claude-opus-5-5: precision 100%, recall 100% (TP=55, FP=0, FN=0, TN=48; n=103 audit tasks).
- For claude-opus-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 100% (40/40, 95% CI 91–100%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 100% (15/15, 95% CI 80–100%) of pairs.
- claude-opus-5-5 scored 100% (9/9, 95% CI 70–100%) on difficulty 1–2 tasks and 100% (104/104, 95% CI 96–100%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### claude-sonnet-5-5

- claude-sonnet-5-5 answered 100% (151/151, 95% CI 98–100%) of all tasks correctly; by family, audit tasks 100% (103/103, 95% CI 96–100%); probe tasks 100% (48/48, 95% CI 93–100%). The strongest baseline, always says consistent (baseline), scored 36% (55/151, 95% CI 29–44%); the 95% intervals do not overlap, with claude-sonnet-5-5 higher than the baseline.
- claude-sonnet-5-5 raised no false alarm on 48 clean dashboards (false-positive rate 0%, 95% upper bound 7%).
- Among faulty dashboards that claude-sonnet-5-5 flagged, it named the right panel in 100% (55/55, 95% CI 93–100%) of cases.
- Detection of faulty dashboards by claude-sonnet-5-5: precision 100%, recall 100% (TP=55, FP=0, FN=0, TN=48; n=103 audit tasks).
- For claude-sonnet-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 100% (40/40, 95% CI 91–100%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 100% (15/15, 95% CI 80–100%) of pairs.
- claude-sonnet-5-5 scored 100% (9/9, 95% CI 70–100%) on difficulty 1–2 tasks and 100% (104/104, 95% CI 96–100%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### claude-haiku-5-5

- claude-haiku-5-5 answered 97% (147/151, 95% CI 93–99%) of all tasks correctly; by family, audit tasks 97% (100/103, 95% CI 92–99%); probe tasks 98% (47/48, 95% CI 89–100%). The strongest baseline, always says consistent (baseline), scored 36% (55/151, 95% CI 29–44%); the 95% intervals do not overlap, with claude-haiku-5-5 higher than the baseline.
- Across fault families, claude-haiku-5-5 was most accurate on Blank panel, Status vs threshold and Value mismatch (tied): 100% (11/11, 95% CI 74–100%); and least accurate on Label vs bar height and Legend swap (tied): 91% (10/11, 95% CI 62–98%). The 95% intervals of the best family and the worst family overlap, so no difference is established.
- claude-haiku-5-5 flagged 1 of 48 clean dashboards as faulty (false-positive rate 2%, 95% CI 0–11%).
- Among faulty dashboards that claude-haiku-5-5 flagged, it named the right panel in 100% (53/53, 95% CI 93–100%) of cases.
- Detection of faulty dashboards by claude-haiku-5-5: precision 98%, recall 96% (TP=53, FP=1, FN=2, TN=47; n=103 audit tasks).
- For claude-haiku-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 92% (37/40, 95% CI 80–97%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 93% (14/15, 95% CI 70–99%) of pairs.
- By capability, claude-haiku-5-5 was strongest at Counting, Missing-content detection and Status colour reading (tied): 100% (8/8, 95% CI 68–100%); and weakest at Table lookup: 90% (9/10, 95% CI 60–98%). The 95% intervals of the strongest capability and the weakest overlap, so no difference is established.
- claude-haiku-5-5 scored 100% (9/9, 95% CI 70–100%) on difficulty 1–2 tasks and 97% (101/104, 95% CI 92–99%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### gemini-2.5-flash

- gemini-2.5-flash answered 49% (74/151, 95% CI 41–57%) of all tasks correctly; by family, audit tasks 27% (28/103, 95% CI 20–36%); probe tasks 96% (46/48, 95% CI 86–99%). The strongest baseline, always says consistent (baseline), scored 36% (55/151, 95% CI 29–44%); the 95% intervals of gemini-2.5-flash and the baseline overlap, so no difference is established.
- Across fault families, gemini-2.5-flash was most accurate on Blank panel: 91% (10/11, 95% CI 62–98%); and least accurate on Label vs bar height: 0% (0/11, 95% CI 0–26%). The 95% intervals do not overlap, with the best family higher than the worst family.
- gemini-2.5-flash flagged 42 of 48 clean dashboards as faulty (false-positive rate 88%, 95% CI 75–94%).
- Among faulty dashboards that gemini-2.5-flash flagged, it named the right panel in 43% (22/51, 95% CI 31–57%) of cases.
- Detection of faulty dashboards by gemini-2.5-flash: precision 55%, recall 93% (TP=51, FP=42, FN=4, TN=6; n=103 audit tasks).
- For gemini-2.5-flash: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 12% (5/40, 95% CI 5–26%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 80% (12/15, 95% CI 55–93%) of pairs.
- By capability, gemini-2.5-flash was strongest at Comparison: 94% (17/18, 95% CI 74–99%); and weakest at Label vs geometry: 19% (5/27, 95% CI 8–37%). The 95% intervals do not overlap, with the strongest capability higher than the weakest.
- gemini-2.5-flash scored 100% (9/9, 95% CI 70–100%) on difficulty 1–2 tasks and 36% (37/104, 95% CI 27–45%) on difficulty 4–5 tasks. The 95% intervals do not overlap, with easy tasks higher than hard tasks.

### gemini-3.1-flash-lite

- gemini-3.1-flash-lite answered 47% (71/151, 95% CI 39–55%) of all tasks correctly; by family, audit tasks 23% (24/103, 95% CI 16–32%); probe tasks 98% (47/48, 95% CI 89–100%). The strongest baseline, always says consistent (baseline), scored 36% (55/151, 95% CI 29–44%); the 95% intervals of gemini-3.1-flash-lite and the baseline overlap, so no difference is established.
- Across fault families, gemini-3.1-flash-lite was most accurate on Status vs threshold: 100% (11/11, 95% CI 74–100%); and least accurate on Label vs bar height and Legend swap (tied): 0% (0/11, 95% CI 0–26%). The 95% intervals do not overlap, with the best family higher than the worst family.
- gemini-3.1-flash-lite flagged 48 of 48 clean dashboards as faulty (false-positive rate 100%, 95% CI 93–100%).
- Among faulty dashboards that gemini-3.1-flash-lite flagged, it named the right panel in 45% (24/53, 95% CI 33–59%) of cases.
- Detection of faulty dashboards by gemini-3.1-flash-lite: precision 52%, recall 96% (TP=53, FP=48, FN=2, TN=0; n=103 audit tasks).
- For gemini-3.1-flash-lite: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 0% (0/40, 95% CI 0–9%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 73% (11/15, 95% CI 48–89%) of pairs.
- By capability, gemini-3.1-flash-lite was strongest at Comparison and Table lookup (tied): 100% (18/18, 95% CI 82–100%); and weakest at Label vs geometry: 0% (0/27, 95% CI 0–12%). The 95% intervals do not overlap, with the strongest capability higher than the weakest.
- gemini-3.1-flash-lite scored 100% (9/9, 95% CI 70–100%) on difficulty 1–2 tasks and 33% (34/104, 95% CI 24–42%) on difficulty 4–5 tasks. The 95% intervals do not overlap, with easy tasks higher than hard tasks.

### Visual dependence

- On audit tasks claude-haiku-5-5 scored 97% (100/103, 95% CI 92–99%) with the image and 67% (69/103, 95% CI 57–75%) with the text layer without the image. The 95% intervals do not overlap, with the image higher than the no-image condition.
- Largest image-versus-text-layer gap for claude-haiku-5-5: Status vs threshold, image 100% (11/11, 95% CI 74–100%) versus text layer 0% (0/11, 95% CI 0–26%), a difference of 100 percentage points; the 95% intervals do not overlap, with image higher than text layer.
- Smallest image-versus-text-layer gap for claude-haiku-5-5: Value mismatch, image 100% (11/11, 95% CI 74–100%) versus text layer 100% (11/11, 95% CI 74–100%); the 95% intervals of image and text layer overlap, so no difference is established.
- On audit tasks claude-sonnet-5-5 scored 100% (103/103, 95% CI 96–100%) with the image and 53% (55/103, 95% CI 44–63%) with the text layer without the image. The 95% intervals do not overlap, with the image higher than the no-image condition.
- Largest image-versus-text-layer gap for claude-sonnet-5-5: Legend swap, image 100% (11/11, 95% CI 74–100%) versus text layer 0% (0/11, 95% CI 0–26%), a difference of 100 percentage points; the 95% intervals do not overlap, with image higher than text layer.
- Smallest image-versus-text-layer gap for claude-sonnet-5-5: Blank panel, image 100% (11/11, 95% CI 74–100%) versus text layer 100% (11/11, 95% CI 74–100%); the 95% intervals of image and text layer overlap, so no difference is established.

### Baselines

- The no-model baseline always says consistent scored 36% (55/151, 95% CI 29–44%) overall; it detected 0% of faulty dashboards.
- The no-model baseline uniform random scored 21% (31/151, 95% CI 15–28%) overall; it detected 42% of faulty dashboards.
- The no-model baseline always faulty (majority class) scored 9% (13/151, 95% CI 5–14%) overall; it detected 100% of faulty dashboards.

## Limitations, scope and reproduction

- **Static synthetic images.** The dashboards are rendered from specifications, not captured from live BI tools. Real dashboards have more fonts, densities and rendering quirks; synthetic-to-real transfer is not tested here.
- **Five fault families plus a clean control.** Staleness, unit and axis-truncation faults are not covered.
- **Model variability.** Through the API providers temperature 0 is requested but not always honoured or accepted; through the Claude Code route (`claude_cli`) temperature cannot be set at all (provider default, recorded as -1). Results are a snapshot at the run date with one fixed prompt version, one attempt per task and no per-model tuning, so run-to-run variance is not measured and repeating a run can change a few answers.
- **The text layer is an upper bound for text-only OCR.** It contains the exact printed strings in reading order; real OCR would be noisier. So the measured image-versus-text gap is conservative.
- **Sample sizes.** Many cells hold few tasks, so intervals are wide; differences smaller than the intervals are not claimed.
- **Ceiling effect.** The best image-condition run answers at least 99% of the tasks correctly, so this task set cannot separate models that are at or near that level; it can only show where weaker models and the no-image conditions fail.
- **Answer key risk.** The key comes from the generator; independent re-measurement, mutation testing and (when present) human review reduce, but do not eliminate, the chance of a wrong reference answer.
- **Leaky probes are labelled.** When a probe's answer could also be read from printed text elsewhere, it is labelled 'text and picture', not 'needs the picture'.

### Reproduce this report

```
RUN=<this run directory>
python -m dashguard build --out $RUN                 # seeded, deterministic dataset + validation
python -m dashguard mutation --out $RUN              # mutation testing of the validators
python -m dashguard review-sheet --out $RUN --n 60   # human-review sample
python -m dashguard repro --out $RUN                  # rebuild from the manifest and compare hashes
python -m dashguard baselines --out $RUN             # no-model reference rows
python -m dashguard eval --out $RUN --provider <anthropic|openai|gemini|file> --model <id>
python -m dashguard eval --out $RUN --provider <p> --model <id> --condition text_layer
python -m dashguard eval --out $RUN --provider <p> --model <id> --condition question_only
python -m dashguard report --out $RUN                # this report
streamlit run app/streamlit_app.py -- --run $RUN     # interactive browser
```

## Declarations

*Every evaluated run in this report, from run_meta.json and responses.jsonl. Provider `file` means answers were collected outside this process and imported.*

| Model id | Provider | Condition | Prompt | Temperature | Image size | Run date (UTC) | Tasks |
|---|---|---|---|---|---|---|---:|
| claude-opus-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 151 |
| claude-sonnet-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 151 |
| claude-haiku-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 151 |
| claude-haiku-5-5 | claude_cli | text_layer | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 151 |
| claude-sonnet-5-5 | claude_cli | text_layer | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 151 |
| gemini-2.5-flash | gemini | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 151 |
| gemini-3.1-flash-lite | gemini | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 151 |
| always_consistent (baseline, no model) | baseline:always_consistent | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 151 |
| uniform_random (baseline, no model) | baseline:uniform_random | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 151 |
| always_faulty_majority_class (baseline, no model) | baseline:always_faulty_majority_class | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 151 |

| Tool | Version used for the dataset build |
|---|---|
| Python | 3.13.9 |
| matplotlib (rendering, figures) | 3.10.6 |
| numpy | 2.3.5 |
| pydantic | 2.12.4 |
| platform | Linux-7.0.0-42-generic-x86_64-with-glibc2.39 |

- **Claude Code was used to develop the pipeline** (generators, renderer, validators, evaluation harness, this report and the demo app).
- In the version that produced this report, reference answers, validation and scoring are deterministic code, and question wording comes from fixed templates; no language model writes or judges reference answers.
- Models listed above are the only ones evaluated. Keys are read from environment variables and are never stored in outputs.

---
Generated by `python -m dashguard report`. Every number on this page is read from the run directory; nothing is typed in by hand. Mock runs, if any, appear only in the labelled appendix.
