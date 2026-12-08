# dashguard.faults

Spec-level fault injection. A fault is a mutation of a deep copy of a clean `DashboardSpec`; the renderer draws
the mutated spec verbatim, so the ground truth (`FaultRecord`) is known by construction.

```python
from dashguard.faults import applicable, inject_fault, FaultNotApplicable
if applicable(spec, FaultType.VALUE_MISMATCH):
    faulty, record = inject_fault(spec, FaultType.VALUE_MISMATCH, seed=3)   # input is never mutated
```

* `applicable(spec, type)` is exact: True iff `inject_fault` succeeds for every seed (else it raises `FaultNotApplicable`, a `ValueError`).
  Both are driven by the same `candidates(spec)` function per fault module. `FaultType.NONE` is always applicable and returns an identical copy
  (same `spec_id`, `FaultRecord(NONE)`).
* New `spec_id` = `f"{spec_id}-{fault_type.value}"`. Randomness: `default_rng([seed, type index])` only.
* Only clean candidates qualify (e.g. a bar whose label already disagrees, a legend that is already swapped, a status item that is already
  wrong, a redundancy group whose copies already differ are skipped), so injecting twice never produces a "double fault".

| type | what changes | guarantees | `element` |
|---|---|---|---|
| `value_mismatch` | one rep of a 3-copy group via `apply_rep` | >= 8% relative difference (also vs. the printed true text), different text, same integer digit count when possible (>= 90% in tests), never a digit permutation of the true text; the other two copies untouched | table row label, else None |
| `label_geometry_mismatch` | `drawn_values[i]` OR `printed_labels[i]` | gap >= 22% of the axis range and >= 60 px (plot area assumed 0.55 x canvas height; 0.22 x width for horizontal bars); altered value within [5%, 98%] of `y_max` so `y_max` stays valid; labels must be shown | bar category |
| `blank_panel` | `blank=True` on a bar/line/table | `ext["content_also_in"]` non-empty, every referenced widget exists, is another widget and is not blank | None |
| `status_threshold_mismatch` | one `drawn_state` | differs from `true_state` (== `derive_state`); ok<->alert 50% of the time for ok/alert items | item name |
| `legend_swap` | `color_key` of two legend entries | legend was clean, the two colours differ, `end_labels` is True (independent evidence) | one swapped series |

`FaultRecord.magnitude` (0..1 visibility): value_mismatch `rel_diff / 0.30`, label_geometry `gap_frac / 0.5`, blank 1.0, status 1.0
(ok<->alert) or 0.6, legend_swap 0.8. `evidence_widget_ids`: the two agreeing widgets (value), the other referenced widgets (blank), the widget
itself for faults that carry their own evidence (label/geometry, status value + rule text, legend vs end labels).

Extra `details` beyond the contract: value_mismatch `slot, true_text, shown_text, rel_diff, group_index, rep_index, column`; label_geometry
`original_drawn_value, original_label, axis_range, gap_px_est, text_detectable` (True when a changed label makes printed sums/duplicates disagree,
i.e. detectable without looking at geometry; geometry changes are favoured, 75%, when such text exists); status `steps, rule_text`;
legend `series_colors, legend_colors`.

Limits: the 60 px criterion uses an assumed plot size, not the real render (validators measure the real one). A value mismatch in a table cell
leaves the table's column sum inconsistent as well; that is inherent to corrupting one printed copy.

Tests: `python3 -m pytest tests/tasks/test_faults.py`.

## Hard tier (`applicable(spec, type, tier)` / `inject_fault(spec, type, seed, tier)`)
`tier` defaults to `"standard"` (unchanged behaviour and random streams). The hard knobs (table `dashguard/tiers.py`, `FaultKnobs`):

| type | hard behaviour |
|---|---|
| `value_mismatch` | relative difference 2-5% (minimum 2%); 60% of the attempts are an adjacent-digit transposition (`1,284` vs `1,248`) used only where it lands in 1.5-6%, otherwise a random 2-5% offset. `details["corruption"]` is `"transposition"` or `"offset"` |
| `label_geometry_mismatch` | gap 10-14% of the axis range, no pixel floor (the validator checks the real pixels: at least 15 px and 9%) |
| `status_threshold_mismatch` | magnitude scaled by 0.6; the borderline values come from the scenario |
| `legend_swap` | only the closest palette pair among the chart's series (`closest_pairs`, RGB distance about 80, magnitude 0.5); `details["swatch_distance"]` |
| `blank_panel` | unchanged |

Standard-tier guarantees (>= 8%, >= 22% and >= 60 px) are untouched. Tests: `tests/tasks/test_hard_tier.py`.
