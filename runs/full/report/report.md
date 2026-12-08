# DashGuard Bench: can multimodal models tell when a dashboard is wrong?

A synthetic visual task factory that renders business dashboards with controlled content-integrity faults, derives the reference answers from code, validates them independently, and measures whether frontier models can detect, classify and localise the fault.

run: full | seed: 20261204 | tasks sha256: 941344de7089 | tasks: 296 | real model runs: 10

## Summary

Dashboards are how operations teams decide what to do next. When a number, a bar, a panel or a status light on one of them is wrong, nothing crashes and nothing alerts, so people act on bad information. DashGuard Bench tests whether multimodal models can notice that, using synthetic dashboards where the truth is known by construction.

- **Tasks**: 296 (152 audit + 144 probe, 193 images)
- **Fault families**: 5 + clean (plus clean controls, clean twins, restyled twins)
- **Passed validation**: 296/296 (generated tasks passing every error-level check)
- **Mutants caught**: 100% (779 of 779 deliberately corrupted tasks)
- **Reproducible**: yes (same seed, 193 images compared)
- **Top model accuracy**: 100% (claude-opus-5-5, 95% CI 99–100%, n=296)

### Evidence in this run

- **Dataset built** [present]: 296 tasks on 193 images from 72 scenarios.
- **Independent validation** [present]: 296 of 296 generated tasks passed all error checks; 296 of 296 shipped tasks have a report.
- **Mutation testing** [present]: 779 of 779 corrupted tasks caught.
- **Reproducibility** [present]: Two builds from the same seed are identical.
- **Human review** [partial]: 0 of 60 sampled tasks have a verdict.
- **No-model baselines** [present]: always_consistent, always_faulty_majority_class, uniform_random
- **Model runs** [present]: claude-haiku-5-5, claude-opus-5-5, claude-sonnet-5-5, gemini-2.5-flash, gemini-3.1-flash-lite, meta-llama/llama-4-scout
- **Vision versus text-only** [present]: image, text-layer and question-only runs exist for 2 model(s): claude_cli/claude-haiku-5-5, claude_cli/claude-sonnet-5-5.
- **Every model call answered** [present]: No API errors in 10 model run(s).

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

- **Tasks**: 296 (152 audit, 144 probe)
- **Images**: 193 (unique rendered dashboards)
- **Scenarios**: 72 (base dashboards, each with twins and probes)
- **Rejected**: 0 (dropped by validation before shipping)

#### Dataset balance

![Task counts: Audit tasks by fault family: Value mismatch 16, Label vs bar height 16, Blank panel 16, Status vs threshold 16, Legend swap 16, Clean (no fault) 72; Tasks by variant: base 216, clean_twin](figures/dataset_balance.svg)

Task counts along each axis of variation. Clean (no fault) includes the clean twins of faulty scenarios.

**What this proves:** The benchmark is spread over fault families, three business domains and four visual themes, with a range of difficulty, so a model cannot score well by exploiting one fault type, one look or one domain.

| Panel | Category | Tasks |
|---|---|---:|
| Audit tasks by fault family | Value mismatch | 16 |
| Audit tasks by fault family | Label vs bar height | 16 |
| Audit tasks by fault family | Blank panel | 16 |
| Audit tasks by fault family | Status vs threshold | 16 |
| Audit tasks by fault family | Legend swap | 16 |
| Audit tasks by fault family | Clean (no fault) | 72 |
| Tasks by variant | base | 216 |
| Tasks by variant | clean_twin | 60 |
| Tasks by variant | restyled | 20 |
| Tasks by domain | logistics | 92 |
| Tasks by domain | manufacturing | 112 |
| Tasks by domain | retail | 92 |
| Tasks by theme | contrast | 141 |
| Tasks by theme | dark | 7 |
| Tasks by theme | light | 142 |
| Tasks by theme | warm | 6 |
| Tasks by difficulty | 1 | 4 |
| Tasks by difficulty | 2 | 61 |
| Tasks by difficulty | 3 | 89 |
| Tasks by difficulty | 4 | 115 |
| Tasks by difficulty | 5 | 27 |
| Tasks by family | audit | 152 |
| Tasks by family | probe | 144 |

*Audit tasks by fault family and variant.*

| Audit tasks | base | clean twin | restyled | total |
|---|---:|---:|---:|---:|
| Value mismatch | 12 | 0 | 4 | 16 |
| Label vs bar height | 12 | 0 | 4 | 16 |
| Blank panel | 12 | 0 | 4 | 16 |
| Status vs threshold | 12 | 0 | 4 | 16 |
| Legend swap | 12 | 0 | 4 | 16 |
| Clean (no fault) | 12 | 60 | 0 | 72 |

#### Probe tasks by type and evidence

![Stacked bars: Read a KPI number: readable from text 10; Look up a table cell: readable from text 14; Highest/lowest table row: readable from text 12; Count table rows above a threshold: readable from ](figures/probe_types.svg)

Probe questions by capability tested, split by whether the answer can be read from printed text, needs the picture, or both.

**What this proves:** The probe set mixes text-readable controls (reading a KPI, a table cell) with questions that need geometry or colour (unlabelled bars, line peaks, status lights), so each capability is measured on its own.

| Probe type | Readable from text | Needs the picture | Text and picture | Total |
|---|---:|---:|---:|---:|
| Read a KPI number | 10 | 0 | 0 | 10 |
| Look up a table cell | 14 | 0 | 0 | 14 |
| Highest/lowest table row | 12 | 0 | 0 | 12 |
| Count table rows above a threshold | 15 | 0 | 0 | 15 |
| Estimate a bar value (no labels) | 0 | 18 | 0 | 18 |
| Tallest/shortest bar (no labels) | 0 | 13 | 0 | 13 |
| Compare two bars (no labels) | 0 | 13 | 0 | 13 |
| Peak/low of a line series | 0 | 6 | 0 | 6 |
| Estimate a line value | 0 | 15 | 0 | 15 |
| Colour of a line series | 0 | 10 | 0 | 10 |
| Count status lights of a colour | 0 | 0 | 13 | 13 |
| Colour of a named status light | 0 | 0 | 5 | 5 |

*Meaningful variation: what changes from task to task.*

| Axis of variation | Values present in this dataset |
|---|---|
| Business domain | logistics (92), manufacturing (112), retail (92) |
| Visual theme (palette, contrast) | contrast (141), dark (7), light (142), warm (6) |
| Layout complexity | 1 (18), 2 (139), 3 (139); 3 to 8 panels per dashboard |
| Fault family and location | five families, panel and element chosen by seed |
| Difficulty (1 easiest) | 1 (4), 2 (61), 3 (89), 4 (115), 5 (27) |
| Question type | 12 probe types plus audit |

### Example gallery

One example per fault family, a clean control and a few probes. The model sees the plain image and the question only; the coloured frames here are for the reader: **red** marks the faulty panel, **blue** marks the panels that prove it (or the panel a probe asks about).

#### Value mismatch: audit

Tags: difficulty 3, retail, contrast theme, evidence: readable from printed text

Image: `dataset/images/d20261211-value_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Net sales split by region (chart annotation): printed “Total: 190,956 USD” but the same metric (Net sales) reads “Total: 143,134 USD” in “Net sales” and “Net sales and markdowns per category” (a 33% difference).
- **Evidence in the image:** The other two printed copies of the metric (in “Net sales” and “Net sales and markdowns per category”) agree with each other and disagree with the corrupted one.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: value_mismatch, panel “Net sales split by region”; claude-sonnet-5-5 [correct] said faulty: value_mismatch, panel “Net sales split by region”, element “Total”; claude-haiku-5-5 [correct] said faulty: value_mismatch, panel “Net sales split by region”; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Store return rate status”, element “Airport”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Store return rate status”, element “Airport”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Net sales”

#### Label vs bar height: audit

Tags: difficulty 4, logistics, light theme, evidence: needs the picture

Image: `dataset/images/d20261224-label_geometry_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Parcels by warehouse, bar Newark Hub: printed 19,025 but drawn height about 40,300 (a gap of 35% of the axis range).
- **Evidence in the image:** The bar's top edge can be read against the axis gridlines and does not sit where its printed label says it should.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: label_geometry_mismatch, panel “Parcels by warehouse”, element “Newark Hub”; claude-sonnet-5-5 [correct] said faulty: label_geometry_mismatch, panel “Parcels by warehouse”, element “Newark Hub”; claude-haiku-5-5 [correct] said faulty: label_geometry_mismatch, panel “Parcels by warehouse”, element “Newark Hub”; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Carrier on-time rate monitor”, element “BlueLine”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Carrier on-time rate monitor”, element “BlueLine”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Parcels handled”

#### Blank panel: audit

Tags: difficulty 3, manufacturing, contrast theme, evidence: text and picture

Image: `dataset/images/d20261231-blank_panel.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Defects split by line (bar): the panel is empty (only its frame and title are drawn), although “Defective units”, “Product family summary” and “Weekly defects by hall” still show the data it should display.
- **Evidence in the image:** The panel frame and title are visible with nothing inside, while “Defective units”, “Product family summary” and “Weekly defects by hall” still show the underlying data.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: blank_panel, panel “Defects split by line”; claude-sonnet-5-5 [correct] said faulty: blank_panel, panel “Defects split by line”; claude-haiku-5-5 [correct] said faulty: blank_panel, panel “Defects split by line”; gemini-2.5-flash [correct] said faulty: blank_panel, panel “Defects split by line”; gemini-3.1-flash-lite [correct] said faulty: blank_panel, panel “Defects split by line”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Product family summary”, element “Total”

#### Status vs threshold: audit

Tags: difficulty 4, retail, contrast theme, evidence: needs the picture

Image: `dataset/images/d20261247-status_threshold_mismatch.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Region stock cover status, item Central: value 4.9 days is red under the printed rule (green OK > 14 days | amber WARN 7-14 days | red ALERT < 7 days), but its light is drawn green.
- **Evidence in the image:** The printed value, the threshold rule printed on the panel, and the colour of the light can all be seen together; the colour contradicts the rule.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: status_threshold_mismatch, panel “Region stock cover status”, element “Central”; claude-sonnet-5-5 [correct] said faulty: status_threshold_mismatch, panel “Region stock cover status”, element “Central”; claude-haiku-5-5 [correct] said faulty: status_threshold_mismatch, panel “Region stock cover status”, element “Central”; gemini-2.5-flash [correct] said faulty: status_threshold_mismatch, panel “Region stock cover status”, element “Metro”; gemini-3.1-flash-lite [correct] said faulty: status_threshold_mismatch, panel “Region stock cover status”, element “West”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Net sales split by region”, element “South”

#### Legend swap: audit

Tags: difficulty 4, manufacturing, light theme, evidence: needs the picture

Image: `dataset/images/d20261258-legend_swap.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** Faulty panel: Scrap trend by shift: the legend colours of Night shift and Weekend shift are swapped. The line for Night shift is drawn cyan but the legend shows Night shift as pink; the line for Weekend shift is drawn pink but the legend shows cyan.
- **Evidence in the image:** Each series name is printed at the end of its line in the line's own colour; the legend swatches disagree with those colours.
- **Model answers (real runs):** claude-opus-5-5 [correct] said faulty: legend_swap, panel “Scrap trend by shift”, element “Night shift”; claude-sonnet-5-5 [correct] said faulty: legend_swap, panel “Scrap trend by shift”, element “Night shift”; claude-haiku-5-5 [correct] said faulty: legend_swap, panel “Scrap trend by shift”, element “Night shift and Weekend shift”; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Department downtime monitor”, element “Packaging”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Department downtime monitor”, element “Packaging”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Total production”

#### Clean (no fault): audit

Tags: difficulty 4, manufacturing, contrast theme, evidence: text and picture

Image: `dataset/images/d20261267.png`

- **Question (summary):** Whole-dashboard audit: is it internally consistent? If not, name the fault class, the faulty panel by its printed title and, where it applies, the element.
- **Reference answer:** No fault: the dashboard is internally consistent, so the correct audit answer is “consistent”.
- **Evidence in the image:** Every repeated figure agrees, every bar height matches its printed label, no panel is empty, every status light matches its printed rule, and legend colours match the line colours.
- **Model answers (real runs):** claude-opus-5-5 [correct] said the dashboard is consistent; claude-sonnet-5-5 [correct] said the dashboard is consistent; claude-haiku-5-5 [correct] said the dashboard is consistent; gemini-2.5-flash [wrong] said faulty: status_threshold_mismatch, panel “Department OEE monitor”, element “Stamping”; gemini-3.1-flash-lite [wrong] said faulty: status_threshold_mismatch, panel “Department OEE monitor”, element “Stamping”; meta-llama/llama-4-scout [wrong] said faulty: value_mismatch, panel “Scrap over time by shift”, element “Total: 1,072 units”

#### Probe: Estimate a bar value (no labels)

Tags: difficulty 4, logistics, light theme, evidence: needs the picture

Image: `dataset/images/d20261212-nolabels.png`

- **Question:** The bar chart titled "Parcels split by carrier" shows no value labels. Using its vertical value axis and gridlines, estimate the value of the bar for "Delta Haul". Answer with a number (in parcels).
- **Reference answer:** In “Parcels split by carrier”, the bar for “Delta Haul” is about 4,580 parcels (accepted within ±720). No labels are printed, so it is read from the axis.
- **Evidence in the image:** Value labels are hidden on this chart, so the answer is read from bar heights against the axis and gridlines.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 4600.0; claude-sonnet-5-5 [correct] answered 4600.0; claude-haiku-5-5 [correct] answered 4600.0; gemini-2.5-flash [correct] answered 4500.0; gemini-3.1-flash-lite [correct] answered 4500.0; meta-llama/llama-4-scout [correct] answered 4500.0

#### Probe: Colour of a line series

Tags: difficulty 3, logistics, light theme, evidence: needs the picture

Image: `dataset/images/d20261218-label_geometry_mismatch.png`

- **Question:** The line chart titled "Daily holds by mode" prints each series name at the right end of its line, in the same colour as that line. What colour is the line of the series "Sea"?
- **Reference answer:** In “Daily holds by mode”, the line of the series “Sea” is blue.
- **Evidence in the image:** The series name is printed at the right end of its line in the line's colour.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 'blue'; claude-sonnet-5-5 [correct] answered 'blue'; claude-haiku-5-5 [correct] answered 'blue'; gemini-2.5-flash [correct] answered 'blue'; gemini-3.1-flash-lite [correct] answered 'blue'; meta-llama/llama-4-scout [correct] answered 'blue'

#### Probe: Colour of a named status light

Tags: difficulty 2, logistics, contrast theme, evidence: text and picture

Image: `dataset/images/d20261239-blank_panel.png`

- **Question:** In the status panel titled "Warehouse damage rate monitor", what colour is the status light next to "Memphis Hub"?
- **Reference answer:** In “Warehouse damage rate monitor”, the light next to “Memphis Hub” is green.
- **Evidence in the image:** The answer is read from the colour of the status lights in the named panel.
- **Model answers (real runs):** claude-opus-5-5 [correct] answered 'green'; claude-sonnet-5-5 [correct] answered 'green'; claude-haiku-5-5 [correct] answered 'green'; gemini-2.5-flash [correct] answered 'green'; gemini-3.1-flash-lite [correct] answered 'green'; meta-llama/llama-4-scout [correct] answered 'green'

> **The exact audit question shown to models with every audit image:** This image is a business operations dashboard. Review it carefully and decide whether its content is internally consistent. A dashboard is faulty if it contains exactly one of these defects: - value_mismatch: The same metric is printed in three places (e.g. KPI card, a table total, a chart annotation). Two agree and one shows a different number. - label_geometry_mismatch: A printed value label on a bar does not match how tall the bar is actually drawn against the axis scale. - blank_panel: A panel that should contain a chart or table is empty, although other panels show that the data exists. - status_threshold_mismatch: A status light colour contradicts the item's value and the threshold rule printed on the panel. - legend_swap: The legend swatch colours are assigned to the wrong series: the legend disagrees with the coloured series names printed at the end of the lines. If no defect is present, the dashboard is consistent. Identify the faulty panel by its exact printed title and, if applicable, the specific element (bar category, series, table row or status item name).

## Validation evidence

Reference answers are not trusted just because the generator wrote them. A second code path re-measures bar heights, light colours and legend swatches from the picture and compares the printed text with the renderer's own record (not OCR), and a mutation test checks that this second path really catches errors.

**Independence.** Generation side: a seeded specification, a code-injected fault with a fault record, and a reference answer derived by deterministic Python. Validation side: the renderer's text layer (not OCR) and measured pixels are used to re-derive the answer without the specification's truth, and disagreements reject the task; mutation testing checks the validator. Evaluated models only see the image and the question.

#### Validation checks: pass rate per check

![Validation pass rate per check: answer_format 100%; blind_safety 100%; evidence_sufficiency 100%; image_integrity 100%; layout_legibility 100%; meta_consistency 100%; pixel_rederivation 100%; spec_val](figures/validation_checks.svg)

For each independent check, the share of the 296 generated tasks that passed it. Tasks failing an error-level check are rejected.

**What this proves:** 296 of 296 generated tasks passed every error-level check; the shipped dataset contains only those. Checks below 100% show what the validators actually catch.

| Check | Evaluated | Passed | Failed (error) | Failed (warn) | Pass rate [95% CI] |
|---|---:|---:|---:|---:|---:|
| answer_format | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| blind_safety | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| evidence_sufficiency | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| image_integrity | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| layout_legibility | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| meta_consistency | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| pixel_rederivation | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| spec_valid | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| text_layer_rederivation | 296 | 296 | 0 | 0 | 100.0% [99–100] |
| visual_dependence | 296 | 296 | 0 | 0 | 100.0% [99–100] |

Per-check results cover all 296 generated tasks, including those that were rejected. Accepted tasks in the dataset: 296.

rejected.json is absent: no task was rejected and no build error occurred.

### Mutation testing: does the validator notice corrupted tasks?

#### Mutation catch rate by corruption kind

![Mutation catch rate by kind: answer_swapped_with_other_task 100%; audit_clean_labelled_faulty 100%; audit_consistent_flag_flipped 100%; audit_faulty_labelled_clean 100%; audit_wrong_fault_type 100%; a](figures/mutation_catch.svg)

Each mutant is a task deliberately corrupted (wrong answer, wrong panel, swapped image, tampered fault record ...). Overall 779 of 779 caught (100.0%, 95% CI 100–100%).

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
| bool_flipped | 13 | 13 | 0 |
| choice_wrong_option | 30 | 30 | 0 |
| count_wrong | 28 | 28 | 0 |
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
| number_wrong_beyond_tolerance | 30 | 30 | 0 |
| pixel_tamper | 30 | 30 | 0 |
| pixel_tamper_hashfixed | 30 | 30 | 0 |
| question_title_renamed_nonexistent | 30 | 30 | 0 |
| spec_tamper_after_render | 30 | 30 | 0 |
| spec_tamper_after_render_hashfixed | 30 | 30 | 0 |

No mutant survived.

### Reproducibility

| Seed | tasks sha256 (build A) | tasks sha256 (build B) | Identical | Images compared | Image hash mismatches |
|---|---|---|---|---|---|
| 20261204 | 941344de7089ea6f | 941344de7089ea6f | yes | 193 | 0 |

> **Result** Two builds from the same seed on this software stack produced identical tasks and identical images (other stacks give the same tasks but slightly different pixels).

### Human review

A random sample of **60** tasks was exported for manual checking (`human_review/review.csv`). Verdicts recorded: **0** of 60 (column `answer_correct(y/n)`; none recorded yet).

## Model results

Scoring is deterministic string and number comparison against the hidden reference answer; no model judges another model. An audit answer counts as correct when it flags the fault **and** names the right fault class **and** the right panel (a wrong element name is tracked separately). Baselines are no-model reference rows.

### Leaderboard

*Leaderboard (image condition). Cells: rate [95% Wilson interval]. Models first, no-model baselines as reference rows.*

| Run | Tasks scored | Overall | Audit | Probe | Detection macro-F1 | Clean false alarms | Names right panel |
|---|---:|---:|---:|---:|---:|---:|---:|
| claude-opus-5-5 | 296 | 100% [99–100] | 100% [98–100] | 100% [97–100] | 100% | 0% [0–5] | 100% [95–100] |
| claude-sonnet-5-5 | 296 | 100% [99–100] | 100% [98–100] | 100% [97–100] | 100% | 0% [0–5] | 100% [95–100] |
| claude-haiku-5-5 | 296 | 98% [96–99] | 98% [94–99] | 99% [95–100] | 98% | 0% [0–5] | 100% [95–100] |
| gemini-2.5-flash | 296 | 61% [56–67] | 27% [21–35] | 98% [94–99] | 43% | 90% [81–95] | 46% [35–57] |
| gemini-3.1-flash-lite | 296 | 60% [54–66] | 26% [20–34] | 96% [91–98] | 34% | 100% [95–100] | 50% [39–61] |
| meta-llama/llama-4-scout | 296 | 43% [38–49] | 5% [2–9] | 84% [77–89] | 39% | 94% [87–98] | 8% [4–16] |
| always says consistent (baseline) | 296 | 29% [24–34] | 47% [40–55] | 10% [6–16] | 32% | 0% [0–5] | n/a |
| uniform random (baseline) | 296 | 20% [16–25] | 22% [16–30] | 18% [13–25] | 50% | 53% [41–64] | 0% [0–8] |
| always faulty (majority class) (baseline) | 296 | 13% [9–17] | 0% [0–2] | 26% [20–34] | 34% | 100% [95–100] | 0% [0–5] |

*Clean false alarms = clean dashboards not answered 'consistent' (lower is better). Names right panel = among faulty dashboards the model flagged. Sensitivity, invariance and n per cell are in the data tables below.*

#### Accuracy with 95% intervals

![Accuracy with 95% intervals. All tasks / overall: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 98%, gemini-2.5-flash 61%, gemini-3.1-flash-lite 60%, meta-llama/llama-4-scout 43%, alw](figures/leaderboard.svg)

Share of tasks answered correctly, with a Wilson 95% interval; models in blue, no-model baselines in gray.

**What this proves:** Where an interval does not overlap a baseline's, the model is doing something a trivial strategy cannot; where two intervals overlap, the data do not separate those two runs.

| Run | All tasks | Audit | Probe |
|---|---|---|---|
| claude-opus-5-5 | 100% [99–100] n=296 | 100% [98–100] n=152 | 100% [97–100] n=144 |
| claude-sonnet-5-5 | 100% [99–100] n=296 | 100% [98–100] n=152 | 100% [97–100] n=144 |
| claude-haiku-5-5 | 98% [96–99] n=296 | 98% [94–99] n=152 | 99% [95–100] n=144 |
| gemini-2.5-flash | 61% [56–67] n=296 | 27% [21–35] n=152 | 98% [94–99] n=144 |
| gemini-3.1-flash-lite | 60% [54–66] n=296 | 26% [20–34] n=152 | 96% [91–98] n=144 |
| meta-llama/llama-4-scout | 43% [38–49] n=296 | 5% [2–9] n=152 | 84% [77–89] n=144 |
| always says consistent (baseline) | 29% [24–34] n=296 | 47% [40–55] n=152 | 10% [6–16] n=144 |
| uniform random (baseline) | 20% [16–25] n=296 | 22% [16–30] n=152 | 18% [13–25] n=144 |
| always faulty (majority class) (baseline) | 13% [9–17] n=296 | 0% [0–2] n=152 | 26% [20–34] n=144 |

### Where each model succeeds and fails

#### Accuracy by fault family

![Accuracy heatmap. Value mismatch: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 94%, gemini-2.5-flash 12%, gemini-3.1-flash-lite 19%, meta-llama/llama-4-scout 12%, always says consist](figures/heat_fault_type.svg)

Audit accuracy for each fault family; the last row is the clean control (correct = answered 'consistent').

**What this proves:** Fault families are not equally hard: a model strong on printed-number faults can still fail on faults that only show in geometry or colour, and the clean row shows whether it over-reports.

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | meta-llama/llama-4-scout | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|---|
| Value mismatch | 100% [81–100] n=16 | 100% [81–100] n=16 | 94% [72–99] n=16 | 12% [3–36] n=16 | 19% [7–43] n=16 | 12% [3–36] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| Label vs bar height | 100% [81–100] n=16 | 100% [81–100] n=16 | 94% [72–99] n=16 | 6% [1–28] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| Blank panel | 100% [81–100] n=16 | 100% [81–100] n=16 | 100% [81–100] n=16 | 100% [81–100] n=16 | 100% [81–100] n=16 | 6% [1–28] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| Status vs threshold | 100% [81–100] n=16 | 100% [81–100] n=16 | 94% [72–99] n=16 | 81% [57–93] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| Legend swap | 100% [81–100] n=16 | 100% [81–100] n=16 | 100% [81–100] n=16 | 12% [3–36] n=16 | 31% [14–56] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| Clean (no fault) | 100% [95–100] n=72 | 100% [95–100] n=72 | 100% [95–100] n=72 | 10% [5–19] n=72 | 0% [0–5] n=72 | 6% [2–13] n=72 | 100% [95–100] n=72 | 47% [36–59] n=72 | 0% [0–5] n=72 |

#### Accuracy by probe type

![Accuracy heatmap. Read a KPI number: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 100%, gemini-2.5-flash 100%, gemini-3.1-flash-lite 100%, meta-llama/llama-4-scout 100%, always says ](figures/heat_probe_type.svg)

Accuracy on each single-capability question type.

**What this proves:** Single-skill probes separate reading printed text (usually easy) from estimating geometry and colours (usually harder).

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | meta-llama/llama-4-scout | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|---|
| Read a KPI number | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 0% [0–28] n=10 | 0% [0–28] n=10 | 0% [0–28] n=10 |
| Look up a table cell | 100% [78–100] n=14 | 100% [78–100] n=14 | 100% [78–100] n=14 | 100% [78–100] n=14 | 100% [78–100] n=14 | 100% [78–100] n=14 | 0% [0–22] n=14 | 0% [0–22] n=14 | 0% [0–22] n=14 |
| Highest/lowest table row | 100% [76–100] n=12 | 100% [76–100] n=12 | 83% [55–95] n=12 | 92% [65–99] n=12 | 92% [65–99] n=12 | 83% [55–95] n=12 | 0% [0–24] n=12 | 17% [5–45] n=12 | 0% [0–24] n=12 |
| Count table rows above a threshold | 100% [80–100] n=15 | 100% [80–100] n=15 | 100% [80–100] n=15 | 87% [62–96] n=15 | 67% [42–85] n=15 | 47% [25–70] n=15 | 0% [0–20] n=15 | 13% [4–38] n=15 | 33% [15–58] n=15 |
| Estimate a bar value (no labels) | 100% [82–100] n=18 | 100% [82–100] n=18 | 100% [82–100] n=18 | 100% [82–100] n=18 | 100% [82–100] n=18 | 89% [67–97] n=18 | 0% [0–18] n=18 | 0% [0–18] n=18 | 11% [3–33] n=18 |
| Tallest/shortest bar (no labels) | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 23% [8–50] n=13 | 23% [8–50] n=13 | 23% [8–50] n=13 |
| Compare two bars (no labels) | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 92% [67–99] n=13 | 31% [13–58] n=13 | 38% [18–64] n=13 | 69% [42–87] n=13 |
| Peak/low of a line series | 100% [61–100] n=6 | 100% [61–100] n=6 | 100% [61–100] n=6 | 100% [61–100] n=6 | 100% [61–100] n=6 | 100% [61–100] n=6 | 50% [19–81] n=6 | 17% [3–56] n=6 | 50% [19–81] n=6 |
| Estimate a line value | 100% [80–100] n=15 | 100% [80–100] n=15 | 100% [80–100] n=15 | 100% [80–100] n=15 | 100% [80–100] n=15 | 47% [25–70] n=15 | 0% [0–20] n=15 | 7% [1–30] n=15 | 7% [1–30] n=15 |
| Colour of a line series | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 100% [72–100] n=10 | 30% [11–60] n=10 | 50% [24–76] n=10 | 40% [17–69] n=10 |
| Count status lights of a colour | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 100% [77–100] n=13 | 85% [58–96] n=13 | 0% [0–23] n=13 | 46% [23–71] n=13 | 77% [50–92] n=13 |
| Colour of a named status light | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 100% [57–100] n=5 | 20% [4–62] n=5 | 20% [4–62] n=5 | 20% [4–62] n=5 |

#### Strengths and weaknesses profile by capability

![Accuracy heatmap. Text reading: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 98%, gemini-2.5-flash 50%, gemini-3.1-flash-lite 54%, meta-llama/llama-4-scout 35%, always says consisten](figures/heat_capability.svg)

Accuracy over all tasks tagged with each capability (a task can carry several tags).

**What this proves:** This is the per-model strengths and weaknesses profile: read down a column to see which visual capabilities that model has and lacks.

| Category | claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5 | gemini-2.5-flash | gemini-3.1-flash-lite | meta-llama/llama-4-scout | always says consistent (baseline) | uniform random (baseline) | always faulty (majority class) (baseline) |
|---|---|---|---|---|---|---|---|---|---|
| Text reading | 100% [95–100] n=80 | 100% [95–100] n=80 | 98% [91–99] n=80 | 50% [39–61] n=80 | 54% [43–64] n=80 | 35% [25–46] n=80 | 30% [21–41] n=80 | 15% [9–24] n=80 | 0% [0–5] n=80 |
| Table lookup | 100% [91–100] n=41 | 100% [91–100] n=41 | 95% [84–99] n=41 | 93% [81–97] n=41 | 85% [72–93] n=41 | 76% [61–86] n=41 | 0% [0–9] n=41 | 10% [4–23] n=41 | 12% [5–26] n=41 |
| Bar height estimation | 100% [95–100] n=72 | 100% [95–100] n=72 | 99% [93–100] n=72 | 62% [51–73] n=72 | 61% [50–72] n=72 | 58% [47–69] n=72 | 26% [18–38] n=72 | 17% [10–27] n=72 | 19% [12–30] n=72 |
| Line trend reading | 100% [93–100] n=49 | 100% [93–100] n=49 | 100% [93–100] n=49 | 47% [34–61] n=49 | 53% [39–66] n=49 | 27% [16–40] n=49 | 31% [20–45] n=49 | 12% [6–24] n=49 | 8% [3–19] n=49 |
| Legend colour mapping | 100% [93–100] n=50 | 100% [93–100] n=50 | 100% [93–100] n=50 | 36% [24–50] n=50 | 30% [19–44] n=50 | 20% [11–33] n=50 | 54% [40–67] n=50 | 32% [21–46] n=50 | 8% [3–19] n=50 |
| Status colour reading | 100% [94–100] n=58 | 100% [94–100] n=58 | 98% [91–100] n=58 | 66% [53–76] n=58 | 59% [46–70] n=58 | 28% [18–40] n=58 | 43% [31–56] n=58 | 38% [27–51] n=58 | 19% [11–31] n=58 |
| Cross-widget reconciliation | 100% [95–100] n=68 | 100% [95–100] n=68 | 99% [92–100] n=68 | 35% [25–47] n=68 | 28% [19–40] n=68 | 9% [4–18] n=68 | 53% [41–64] n=68 | 26% [17–38] n=68 | 0% [0–5] n=68 |
| Label vs geometry | 100% [91–100] n=40 | 100% [91–100] n=40 | 98% [87–100] n=40 | 18% [9–32] n=40 | 0% [0–9] n=40 | 2% [0–13] n=40 | 60% [45–74] n=40 | 28% [16–43] n=40 | 0% [0–9] n=40 |
| Missing-content detection | 100% [91–100] n=40 | 100% [91–100] n=40 | 100% [91–100] n=40 | 55% [40–69] n=40 | 40% [26–55] n=40 | 5% [1–17] n=40 | 60% [45–74] n=40 | 35% [22–50] n=40 | 0% [0–9] n=40 |
| Counting | 100% [88–100] n=28 | 100% [88–100] n=28 | 100% [88–100] n=28 | 93% [77–98] n=28 | 82% [64–92] n=28 | 64% [46–79] n=28 | 0% [0–12] n=28 | 29% [15–47] n=28 | 54% [36–70] n=28 |
| Comparison | 100% [93–100] n=53 | 100% [93–100] n=53 | 96% [87–99] n=53 | 94% [85–98] n=53 | 89% [77–95] n=53 | 79% [67–88] n=53 | 13% [7–25] n=53 | 23% [13–36] n=53 | 32% [21–45] n=53 |

### Detection: is the dashboard faulty at all?

#### Detection precision, recall and F1

![Detection precision, recall and F1. Detecting faulty dashboards (positive class = faulty) / precision: claude-opus-5-5 100%, claude-sonnet-5-5 100%, claude-haiku-5-5 100%, gemini-2.5-flash 54%, gemini](figures/detection_prf.svg)

Treating 'faulty' as the positive class on audit tasks: how many flagged dashboards were really faulty (precision), and how many faulty dashboards were flagged (recall). A missing marker means the measure is undefined (for example precision when nothing was flagged).

**What this proves:** High recall with low precision means a model cries wolf; high precision with low recall means it misses faults. Both are needed for a monitoring tool people will trust.

| Run | TP | FP | FN | TN | Precision | Recall | F1 (faulty) | Macro-F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claude-opus-5-5 | 80 | 0 | 0 | 72 | 100% | 100% | 100% | 100% |
| claude-sonnet-5-5 | 80 | 0 | 0 | 72 | 100% | 100% | 100% | 100% |
| claude-haiku-5-5 | 77 | 0 | 3 | 72 | 100% | 96% | 98% | 98% |
| gemini-2.5-flash | 76 | 65 | 4 | 7 | 54% | 95% | 69% | 43% |
| gemini-3.1-flash-lite | 80 | 72 | 0 | 0 | 53% | 100% | 69% | 34% |
| meta-llama/llama-4-scout | 77 | 68 | 3 | 4 | 53% | 96% | 68% | 39% |
| always says consistent (baseline) | 0 | 0 | 80 | 72 | n/a | 0% | 0% | 32% |
| uniform random (baseline) | 43 | 38 | 37 | 34 | 53% | 54% | 53% | 50% |
| always faulty (majority class) (baseline) | 80 | 72 | 0 | 0 | 53% | 100% | 69% | 34% |

### Trustworthiness: false alarms, localisation, sensitivity, invariance

#### False alarms, localisation, sensitivity and invariance

![Behaviour measures with 95% intervals. Clean false alarms
(lower is better) / Clean false alarms
(lower is better): claude-opus-5-5 0%, claude-sonnet-5-5 0%, claude-haiku-5-5 0%, gemini-2.5-flash 90%,](figures/behaviour.svg)

Four behaviours beyond plain accuracy. Sensitivity pairs a faulty dashboard with its clean twin; invariance pairs a dashboard with a restyled copy that has the same content.

**What this proves:** A model that really inspects content flags the faulty dashboard, stays quiet on its clean twin, and gives the same answer when only the theme changes. Strategies that guess, or key on style, show up as low sensitivity or low invariance.

| Run | Clean false alarms | Localisation (given detected) | Localisation (of all faulty) | Sensitivity | Invariance |
|---|---|---|---|---|---|
| claude-opus-5-5 | 0% [0–5] n=72 | 100% [95–100] n=80 | 100% [95–100] n=80 | 100% [94–100] n=60 | 100% [84–100] n=20 |
| claude-sonnet-5-5 | 0% [0–5] n=72 | 100% [95–100] n=80 | 100% [95–100] n=80 | 100% [94–100] n=60 | 100% [84–100] n=20 |
| claude-haiku-5-5 | 0% [0–5] n=72 | 100% [95–100] n=77 | 96% [90–99] n=80 | 95% [86–98] n=60 | 95% [76–99] n=20 |
| gemini-2.5-flash | 90% [81–95] n=72 | 46% [35–57] n=76 | 44% [33–55] n=80 | 0% [0–6] n=60 | 60% [39–78] n=20 |
| gemini-3.1-flash-lite | 100% [95–100] n=72 | 50% [39–61] n=80 | 50% [39–61] n=80 | 0% [0–6] n=60 | 85% [64–95] n=20 |
| meta-llama/llama-4-scout | 94% [87–98] n=72 | 8% [4–16] n=77 | 8% [3–15] n=80 | 5% [2–14] n=60 | 65% [43–82] n=20 |
| always says consistent (baseline) | 0% [0–5] n=72 | n/a | 0% [0–5] n=80 | 0% [0–6] n=60 | 100% [84–100] n=20 |
| uniform random (baseline) | 53% [41–64] n=72 | 0% [0–8] n=43 | 0% [0–5] n=80 | 23% [14–35] n=60 | 10% [3–30] n=20 |
| always faulty (majority class) (baseline) | 100% [95–100] n=72 | 0% [0–5] n=80 | 0% [0–5] n=80 | 0% [0–6] n=60 | 100% [84–100] n=20 |

### What kind of mistakes?

#### Error categories

![Stacked bars: claude-haiku-5-5: Missed fault 3, Wrong probe answer 2; gemini-2.5-flash: False alarm (clean flagged faulty) 64, Missed fault 3, Right panel area, wrong fault class 40, Wrong panel named](figures/error_categories.svg)

Every incorrect response falls into exactly one category. Bars are shares of that run's errors; the number at the end is its error count.

**What this proves:** The mix of mistakes says what to fix: missed faults mean weak inspection, false alarms mean over-reporting, wrong panel or class mean the model noticed something but could not pin it down.

| Run | Errors | False alarm (clean flagged faulty) | Missed fault | Right panel area, wrong fault class | Wrong panel named | Wrong probe answer | Unusable answer format | No answer (empty or API error) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| claude-haiku-5-5 | 5 | 0 | 3 | 0 | 0 | 2 | 0 | 0 |
| gemini-2.5-flash | 114 | 64 | 3 | 40 | 2 | 3 | 2 | 0 |
| gemini-3.1-flash-lite | 118 | 69 | 0 | 39 | 1 | 6 | 3 | 0 |
| meta-llama/llama-4-scout | 168 | 68 | 3 | 60 | 14 | 23 | 0 | 0 |
| always says consistent (baseline) | 210 | 0 | 80 | 0 | 0 | 130 | 0 | 0 |
| uniform random (baseline) | 236 | 38 | 37 | 36 | 7 | 118 | 0 | 0 |
| always faulty (majority class) (baseline) | 258 | 72 | 0 | 64 | 16 | 106 | 0 | 0 |

### Does accuracy fall as tasks get harder?

#### Accuracy by task difficulty

![Accuracy by difficulty. claude-opus-5-5: d1 100%, d2 100%, d3 100%, d4 100%, d5 100%; claude-sonnet-5-5: d1 100%, d2 100%, d3 100%, d4 100%, d5 100%; claude-haiku-5-5: d1 100%, d2 97%, d3 99%, d4 100%](figures/difficulty_curve.svg)

Accuracy at each difficulty level (derived from fault visibility, density and capability), with the 95% interval as a shaded band.

**What this proves:** If the benchmark difficulty labels mean anything, accuracy should trend down as they rise. Wide bands mean few tasks at that level.

| Run | difficulty 1 | difficulty 2 | difficulty 3 | difficulty 4 | difficulty 5 |
|---|---|---|---|---|---|
| claude-opus-5-5 | 100% [51–100] n=4 | 100% [94–100] n=61 | 100% [96–100] n=89 | 100% [97–100] n=115 | 100% [88–100] n=27 |
| claude-sonnet-5-5 | 100% [51–100] n=4 | 100% [94–100] n=61 | 100% [96–100] n=89 | 100% [97–100] n=115 | 100% [88–100] n=27 |
| claude-haiku-5-5 | 100% [51–100] n=4 | 97% [89–99] n=61 | 99% [94–100] n=89 | 100% [97–100] n=115 | 93% [77–98] n=27 |
| gemini-2.5-flash | 100% [51–100] n=4 | 89% [78–94] n=61 | 63% [53–72] n=89 | 50% [41–59] n=115 | 41% [25–59] n=27 |
| gemini-3.1-flash-lite | 100% [51–100] n=4 | 90% [80–95] n=61 | 57% [47–67] n=89 | 50% [41–59] n=115 | 41% [25–59] n=27 |
| meta-llama/llama-4-scout | 100% [51–100] n=4 | 77% [65–86] n=61 | 47% [37–57] n=89 | 25% [18–34] n=115 | 22% [11–41] n=27 |
| always says consistent (baseline) | 0% [0–49] n=4 | 15% [8–26] n=61 | 33% [24–43] n=89 | 33% [25–42] n=115 | 37% [22–56] n=27 |
| uniform random (baseline) | 0% [0–49] n=4 | 28% [18–40] n=61 | 21% [14–31] n=89 | 17% [11–24] n=115 | 19% [8–37] n=27 |
| always faulty (majority class) (baseline) | 0% [0–49] n=4 | 23% [14–35] n=61 | 13% [8–22] n=89 | 10% [5–16] n=115 | 4% [1–18] n=27 |

### Do the tasks need vision? Image versus text layer versus question only

Three conditions run the same questions: **image** (picture plus question), **text layer** (no picture; the dashboard's printed text in reading order, an upper bound for what OCR could extract) and **question only** (nothing but the question). If faults labelled 'needs the picture' are solved only with the image, the benchmark requires vision.

#### Image versus text layer versus question only, by fault family

![Accuracy by condition. claude-haiku-5-5 / image: Value mismatch 94%, Label vs bar height 94%, Blank panel 100%, Status vs threshold 94%, Legend swap 100%, Clean (no fault) 100%; claude-haiku-5-5 / tex](figures/visual_dependence_fault.svg)

Audit accuracy per fault family for each model under each condition, with 95% intervals.

**What this proves:** Where the image marker sits clearly right of the text-layer and question-only markers, the fault cannot be found from printed text or priors alone: those faults require the picture.

| Model | Category | image | text layer (no image) | question only (no image) |
|---|---|---|---|---|
| claude-haiku-5-5 | Value mismatch | 94% [72–99] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | Label vs bar height | 94% [72–99] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | Blank panel | 100% [81–100] n=16 | 94% [72–99] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | Status vs threshold | 94% [72–99] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | Legend swap | 100% [81–100] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | Clean (no fault) | 100% [95–100] n=72 | 100% [95–100] n=72 | 29% [20–41] n=72 |
| claude-sonnet-5-5 | Value mismatch | 100% [81–100] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | Label vs bar height | 100% [81–100] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | Blank panel | 100% [81–100] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | Status vs threshold | 100% [81–100] n=16 | 44% [23–67] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | Legend swap | 100% [81–100] n=16 | 0% [0–19] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | Clean (no fault) | 100% [95–100] n=72 | 57% [45–68] n=72 | 44% [34–56] n=72 |

#### The same comparison by evidence label

![Accuracy by condition. claude-haiku-5-5 / image: readable from printed text 94%, text and picture 100%, needs the picture 96%; claude-haiku-5-5 / text_layer: readable from printed text 100%, text and ](figures/visual_dependence_label.svg)

Audit accuracy grouped by the evidence label assigned at generation time (readable from text / text and picture / needs the picture).

**What this proves:** Tasks labelled 'needs the picture' should show the largest drop without the image; tasks labelled 'readable from text' should not.

| Model | Category | image | text layer (no image) | question only (no image) |
|---|---|---|---|---|
| claude-haiku-5-5 | readable from printed text | 94% [72–99] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 |
| claude-haiku-5-5 | text and picture | 100% [96–100] n=88 | 99% [94–100] n=88 | 24% [16–34] n=88 |
| claude-haiku-5-5 | needs the picture | 96% [86–99] n=48 | 0% [0–7] n=48 | 0% [0–7] n=48 |
| claude-sonnet-5-5 | readable from printed text | 100% [81–100] n=16 | 100% [81–100] n=16 | 0% [0–19] n=16 |
| claude-sonnet-5-5 | text and picture | 100% [96–100] n=88 | 65% [54–74] n=88 | 36% [27–47] n=88 |
| claude-sonnet-5-5 | needs the picture | 100% [93–100] n=48 | 15% [7–27] n=48 | 0% [0–7] n=48 |

*All conditions run so far (real models).*

| Model | Condition | All tasks | Audit | Probe |
|---|---|---:|---:|---:|
| claude-haiku-5-5 | image | 98% [96–99] n=296 | 98% [94–99] n=152 | 99% [95–100] n=144 |
| claude-haiku-5-5 | text layer (no image) | 65% [60–70] n=296 | 68% [60–75] n=152 | 62% [54–70] n=144 |
| claude-haiku-5-5 | question only (no image) | 19% [15–24] n=296 | 14% [9–20] n=152 | 25% [19–33] n=144 |
| claude-opus-5-5 | image | 100% [99–100] n=296 | 100% [98–100] n=152 | 100% [97–100] n=144 |
| claude-sonnet-5-5 | image | 100% [99–100] n=296 | 100% [98–100] n=152 | 100% [97–100] n=144 |
| claude-sonnet-5-5 | text layer (no image) | 62% [57–67] n=296 | 53% [45–60] n=152 | 72% [64–79] n=144 |
| claude-sonnet-5-5 | question only (no image) | 21% [17–26] n=296 | 21% [15–28] n=152 | 22% [16–29] n=144 |
| gemini-2.5-flash | image | 61% [56–67] n=296 | 27% [21–35] n=152 | 98% [94–99] n=144 |
| gemini-3.1-flash-lite | image | 60% [54–66] n=296 | 26% [20–34] n=152 | 96% [91–98] n=144 |
| meta-llama/llama-4-scout | image | 43% [38–49] n=296 | 5% [2–9] n=152 | 84% [77–89] n=144 |

## Findings

Every sentence below is generated from the numbers in this run by a fixed template, with its own n and 95% interval. When two intervals overlap the sentence says so and claims no difference. Nothing here is hand-written interpretation.

### Benchmark quality

- 296 of 296 generated tasks passed every error-level validation check (100%, 95% CI 99–100%); the rest were rejected, not shipped.
- The validators caught 779 of 779 deliberately corrupted tasks (100%, 95% CI 100–100%); 0 mutant(s) survived and are listed.
- Rebuilding the dataset with seed 20261204 gave byte-identical tasks and 0 image hash mismatch(es) over 193 images.

### claude-opus-5-5

- claude-opus-5-5 answered 100% (296/296, 95% CI 99–100%) of all tasks correctly; by family, audit tasks 100% (152/152, 95% CI 98–100%); probe tasks 100% (144/144, 95% CI 97–100%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with claude-opus-5-5 higher than the baseline.
- claude-opus-5-5 raised no false alarm on 72 clean dashboards (false-positive rate 0%, 95% upper bound 5%).
- Among faulty dashboards that claude-opus-5-5 flagged, it named the right panel in 100% (80/80, 95% CI 95–100%) of cases.
- Detection of faulty dashboards by claude-opus-5-5: precision 100%, recall 100% (TP=80, FP=0, FN=0, TN=72; n=152 audit tasks).
- For claude-opus-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 100% (60/60, 95% CI 94–100%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 100% (20/20, 95% CI 84–100%) of pairs.
- claude-opus-5-5 scored 100% (65/65, 95% CI 94–100%) on difficulty 1–2 tasks and 100% (142/142, 95% CI 97–100%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### claude-sonnet-5-5

- claude-sonnet-5-5 answered 100% (296/296, 95% CI 99–100%) of all tasks correctly; by family, audit tasks 100% (152/152, 95% CI 98–100%); probe tasks 100% (144/144, 95% CI 97–100%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with claude-sonnet-5-5 higher than the baseline.
- claude-sonnet-5-5 raised no false alarm on 72 clean dashboards (false-positive rate 0%, 95% upper bound 5%).
- Among faulty dashboards that claude-sonnet-5-5 flagged, it named the right panel in 100% (80/80, 95% CI 95–100%) of cases.
- Detection of faulty dashboards by claude-sonnet-5-5: precision 100%, recall 100% (TP=80, FP=0, FN=0, TN=72; n=152 audit tasks).
- For claude-sonnet-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 100% (60/60, 95% CI 94–100%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 100% (20/20, 95% CI 84–100%) of pairs.
- claude-sonnet-5-5 scored 100% (65/65, 95% CI 94–100%) on difficulty 1–2 tasks and 100% (142/142, 95% CI 97–100%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### claude-haiku-5-5

- claude-haiku-5-5 answered 98% (291/296, 95% CI 96–99%) of all tasks correctly; by family, audit tasks 98% (149/152, 95% CI 94–99%); probe tasks 99% (142/144, 95% CI 95–100%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with claude-haiku-5-5 higher than the baseline.
- Across fault families, claude-haiku-5-5 was most accurate on Blank panel and Legend swap (tied): 100% (16/16, 95% CI 81–100%); and least accurate on Label vs bar height, Status vs threshold and Value mismatch (tied): 94% (15/16, 95% CI 72–99%). The 95% intervals of the best family and the worst family overlap, so no difference is established.
- claude-haiku-5-5 raised no false alarm on 72 clean dashboards (false-positive rate 0%, 95% upper bound 5%).
- Among faulty dashboards that claude-haiku-5-5 flagged, it named the right panel in 100% (77/77, 95% CI 95–100%) of cases.
- Detection of faulty dashboards by claude-haiku-5-5: precision 100%, recall 96% (TP=77, FP=0, FN=3, TN=72; n=152 audit tasks).
- For claude-haiku-5-5: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 95% (57/60, 95% CI 86–98%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 95% (19/20, 95% CI 76–99%) of pairs.
- By capability, claude-haiku-5-5 was strongest at Counting, Legend colour mapping, Line trend reading and Missing-content detection (tied): 100% (28/28, 95% CI 88–100%); and weakest at Table lookup: 95% (39/41, 95% CI 84–99%). The 95% intervals of the strongest capability and the weakest overlap, so no difference is established.
- claude-haiku-5-5 scored 97% (63/65, 95% CI 89–99%) on difficulty 1–2 tasks and 99% (140/142, 95% CI 95–100%) on difficulty 4–5 tasks. The 95% intervals of easy tasks and hard tasks overlap, so no difference is established.

### gemini-2.5-flash

- gemini-2.5-flash answered 61% (182/296, 95% CI 56–67%) of all tasks correctly; by family, audit tasks 27% (41/152, 95% CI 21–35%); probe tasks 98% (141/144, 95% CI 94–99%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with gemini-2.5-flash higher than the baseline.
- Across fault families, gemini-2.5-flash was most accurate on Blank panel: 100% (16/16, 95% CI 81–100%); and least accurate on Label vs bar height: 6% (1/16, 95% CI 1–28%). The 95% intervals do not overlap, with the best family higher than the worst family.
- gemini-2.5-flash flagged 65 of 72 clean dashboards as faulty (false-positive rate 90%, 95% CI 81–95%).
- Among faulty dashboards that gemini-2.5-flash flagged, it named the right panel in 46% (35/76, 95% CI 35–57%) of cases.
- Detection of faulty dashboards by gemini-2.5-flash: precision 54%, recall 95% (TP=76, FP=65, FN=4, TN=7; n=152 audit tasks).
- For gemini-2.5-flash: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 0% (0/60, 95% CI 0–6%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 60% (12/20, 95% CI 39–78%) of pairs.
- By capability, gemini-2.5-flash was strongest at Comparison: 94% (50/53, 95% CI 85–98%); and weakest at Label vs geometry: 18% (7/40, 95% CI 9–32%). The 95% intervals do not overlap, with the strongest capability higher than the weakest.
- gemini-2.5-flash scored 89% (58/65, 95% CI 79–95%) on difficulty 1–2 tasks and 48% (68/142, 95% CI 40–56%) on difficulty 4–5 tasks. The 95% intervals do not overlap, with easy tasks higher than hard tasks.

### gemini-3.1-flash-lite

- gemini-3.1-flash-lite answered 60% (178/296, 95% CI 54–66%) of all tasks correctly; by family, audit tasks 26% (40/152, 95% CI 20–34%); probe tasks 96% (138/144, 95% CI 91–98%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with gemini-3.1-flash-lite higher than the baseline.
- Across fault families, gemini-3.1-flash-lite was most accurate on Blank panel and Status vs threshold (tied): 100% (16/16, 95% CI 81–100%); and least accurate on Label vs bar height: 0% (0/16, 95% CI 0–19%). The 95% intervals do not overlap, with the best family higher than the worst family.
- gemini-3.1-flash-lite flagged 72 of 72 clean dashboards as faulty (false-positive rate 100%, 95% CI 95–100%).
- Among faulty dashboards that gemini-3.1-flash-lite flagged, it named the right panel in 50% (40/80, 95% CI 39–61%) of cases.
- Detection of faulty dashboards by gemini-3.1-flash-lite: precision 53%, recall 100% (TP=80, FP=72, FN=0, TN=0; n=152 audit tasks).
- For gemini-3.1-flash-lite: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 0% (0/60, 95% CI 0–6%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 85% (17/20, 95% CI 64–95%) of pairs.
- By capability, gemini-3.1-flash-lite was strongest at Comparison: 89% (47/53, 95% CI 77–95%); and weakest at Label vs geometry: 0% (0/40, 95% CI 0–9%). The 95% intervals do not overlap, with the strongest capability higher than the weakest.
- gemini-3.1-flash-lite scored 91% (59/65, 95% CI 81–96%) on difficulty 1–2 tasks and 48% (68/142, 95% CI 40–56%) on difficulty 4–5 tasks. The 95% intervals do not overlap, with easy tasks higher than hard tasks.

### meta-llama/llama-4-scout

- meta-llama/llama-4-scout answered 43% (128/296, 95% CI 38–49%) of all tasks correctly; by family, audit tasks 5% (7/152, 95% CI 2–9%); probe tasks 84% (121/144, 95% CI 77–89%). The strongest baseline, always says consistent (baseline), scored 29% (86/296, 95% CI 24–34%); the 95% intervals do not overlap, with meta-llama/llama-4-scout higher than the baseline.
- Across fault families, meta-llama/llama-4-scout was most accurate on Value mismatch: 12% (2/16, 95% CI 3–36%); and least accurate on Label vs bar height, Legend swap and Status vs threshold (tied): 0% (0/16, 95% CI 0–19%). The 95% intervals of the best family and the worst family overlap, so no difference is established.
- meta-llama/llama-4-scout flagged 68 of 72 clean dashboards as faulty (false-positive rate 94%, 95% CI 87–98%).
- Among faulty dashboards that meta-llama/llama-4-scout flagged, it named the right panel in 8% (6/77, 95% CI 4–16%) of cases.
- Detection of faulty dashboards by meta-llama/llama-4-scout: precision 53%, recall 96% (TP=77, FP=68, FN=3, TN=4; n=152 audit tasks).
- For meta-llama/llama-4-scout: relevant-change sensitivity (faulty flagged and its clean twin passed) held for 5% (3/60, 95% CI 2–14%) of pairs; irrelevant-change invariance (same answer after a pure restyle) held for 65% (13/20, 95% CI 43–82%) of pairs.
- By capability, meta-llama/llama-4-scout was strongest at Comparison: 79% (42/53, 95% CI 67–88%); and weakest at Label vs geometry: 2% (1/40, 95% CI 0–13%). The 95% intervals do not overlap, with the strongest capability higher than the weakest.
- meta-llama/llama-4-scout scored 78% (51/65, 95% CI 67–87%) on difficulty 1–2 tasks and 25% (35/142, 95% CI 18–32%) on difficulty 4–5 tasks. The 95% intervals do not overlap, with easy tasks higher than hard tasks.

### Visual dependence

- On audit tasks claude-haiku-5-5 scored 98% (149/152, 95% CI 94–99%) with the image and 68% (103/152, 95% CI 60–75%) with the text layer without the image. The 95% intervals do not overlap, with the image higher than the no-image condition.
- On audit tasks claude-haiku-5-5 scored 98% (149/152, 95% CI 94–99%) with the image and 14% (21/152, 95% CI 9–20%) with the question alone. The 95% intervals do not overlap, with the image higher than the no-image condition.
- Largest image-versus-text-layer gap for claude-haiku-5-5: Legend swap, image 100% (16/16, 95% CI 81–100%) versus text layer 0% (0/16, 95% CI 0–19%), a difference of 100 percentage points; the 95% intervals do not overlap, with image higher than text layer.
- Smallest image-versus-text-layer gap for claude-haiku-5-5: Value mismatch, image 94% (15/16, 95% CI 72–99%) versus text layer 100% (16/16, 95% CI 81–100%); the 95% intervals of image and text layer overlap, so no difference is established.
- On audit tasks claude-sonnet-5-5 scored 100% (152/152, 95% CI 98–100%) with the image and 53% (80/152, 95% CI 45–60%) with the text layer without the image. The 95% intervals do not overlap, with the image higher than the no-image condition.
- On audit tasks claude-sonnet-5-5 scored 100% (152/152, 95% CI 98–100%) with the image and 21% (32/152, 95% CI 15–28%) with the question alone. The 95% intervals do not overlap, with the image higher than the no-image condition.
- Largest image-versus-text-layer gap for claude-sonnet-5-5: Legend swap, image 100% (16/16, 95% CI 81–100%) versus text layer 0% (0/16, 95% CI 0–19%), a difference of 100 percentage points; the 95% intervals do not overlap, with image higher than text layer.
- Smallest image-versus-text-layer gap for claude-sonnet-5-5: Blank panel, image 100% (16/16, 95% CI 81–100%) versus text layer 100% (16/16, 95% CI 81–100%); the 95% intervals of image and text layer overlap, so no difference is established.

### Baselines

- The no-model baseline always says consistent scored 29% (86/296, 95% CI 24–34%) overall; it detected 0% of faulty dashboards.
- The no-model baseline uniform random scored 20% (60/296, 95% CI 16–25%) overall; it detected 54% of faulty dashboards.
- The no-model baseline always faulty (majority class) scored 13% (38/296, 95% CI 9–17%) overall; it detected 100% of faulty dashboards.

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
| claude-opus-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 296 |
| claude-sonnet-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 296 |
| claude-haiku-5-5 | claude_cli | image | v1 | asked -1.0, recorded -1 (provider default) | 1600x1000 | 2026-12-05 | 296 |
| claude-haiku-5-5 | claude_cli | text_layer | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 296 |
| claude-sonnet-5-5 | claude_cli | text_layer | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 296 |
| gemini-2.5-flash | gemini | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |
| gemini-3.1-flash-lite | gemini | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |
| meta-llama/llama-4-scout | openrouter | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |
| claude-sonnet-5-5 | claude_cli | question_only | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 296 |
| claude-haiku-5-5 | claude_cli | question_only | v1 | asked -1.0, recorded -1 (provider default) | n/a | 2026-12-05 | 296 |
| always_consistent (baseline, no model) | baseline:always_consistent | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |
| uniform_random (baseline, no model) | baseline:uniform_random | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |
| always_faulty_majority_class (baseline, no model) | baseline:always_faulty_majority_class | image | v1 | asked 0.0, recorded 0 | 1600x1000 | 2026-12-05 | 296 |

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
