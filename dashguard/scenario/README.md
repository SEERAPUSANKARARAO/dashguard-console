# dashguard.scenario

Seeded generation of **clean, internally consistent** `DashboardSpec`s (the base of every DashGuard task),
the irrelevant-change twin (`restyle`) and the clean-spec invariant checker.

```python
from dashguard.scenario import generate_spec, restyle, check_clean_invariants

spec = generate_spec(seed=7, domain="manufacturing", complexity=2, theme="dark")  # domain/theme None -> seeded pick
assert check_clean_invariants(spec) == []
twin = restyle(spec, "warm")        # same content, only Theme (+ spec_id "<id>-warm") differs
```

Tests: `python3 -m pytest tests/scenario -q` (about 20 s, offline).

## What a spec contains
* Domains `manufacturing`, `retail`, `logistics`, each with its own metrics, entity names, units, titles and sites
  (`catalogue.py`, pure data). Dates in the subtitle are derived from the seed, never from the clock.
* Complexity 1/2/3 gives 3-4 / 5-6 / 7-8 widgets, 4-5 / 5-6 / 6-8 bar categories, 2 / 2-3 / 3-4 line series,
  4-5 / 4-6 / 5-6 table rows, 3-4 / 4-5 / 5-6 status items. Grid 2-3 rows x 3-4 columns, always fully tiled.
  Templates: KPI row on top, KPI column left or right, free guillotine split (`layout.py`); widget ids `w1..wN`
  follow reading order; `spec_id == f"d{seed}"`.
* Data (`datagen.py`): metric A (e.g. total production) is split by the bar chart (dimension 1) and by the table
  (dimension 2), metric B (e.g. scrap) is a table column and the line chart (series = a partition such as shifts,
  trend x seasonality x noise). All parts are integers that sum exactly to the totals; printed text is
  `fmt_number(true value)`. Table has a "Total" row, optional rate column (B/A in %) and an extra additive column.
  Bar and table use different breakdowns, so per-bar numbers are not repeated in text elsewhere.
* Redundancy groups (3 reps in 3 widgets, text written with `models.apply_rep`): group A = KPI value, table total
  cell, bar annotation "Total: 1,250 units". Group B (complexity >= 2 with a second KPI) = KPI, table total cell,
  line annotation. Complexity 1: one group; 2: one or two; 3: two. Rep order is shuffled.
* `ext` hints written by scenario: `content_also_in` (bar/line/table), `total_metric` (charts whose values sum to
  a metric), table `col_agg` / `col_decimals` / `metric_ids`, KPI/status `decimals`, status `metric`.
* Status panels: item count is capped by panel height (4 in a one-row slot of a 3-row grid), mix of states (never all ok), values never on a threshold,
  `rule_text` like `green OK < 3% | amber WARN 3-5% | red ALERT > 5%`.
* Plausibility guards: no two catalogue items describe the same concept (e.g. status "defect rate" is never
  shown next to a scrap/defect table), bar values and line peaks are unambiguous (no ties).

## Determinism
One independent `numpy` stream per concern, derived from `seed` (`datagen.sub_rng`). Same arguments give identical JSON,
also across processes. Content never depends on `theme`; `domain=None`/`theme=None` are picked by their own stream, so
`generate_spec(s, None, c, None)` equals the explicit call with the picked values.

## Limits
* Vertical bar charts only (`horizontal=False`), vertical axis starts at 0, additive metrics have 0 decimals.
* KPI `printed_text` is the bare number (`"1,250"`); unit/caption are separate fields for the renderer.
* `check_clean_invariants` knows nothing about complexity; "content shown elsewhere" is enforced for every widget that
  takes part in a redundancy group. The `ext` based checks (sums, ratios) run only when the hints are present.

## Hard tier (`generate_spec(..., tier="hard")`)
`tier` defaults to `"standard"` and that path is byte-identical to the build that produced `runs/full` (60/60 clean specs compared
equal, the golden test `tests/tiers/test_standard_unchanged.py` pins 51 frozen tasks). All knobs live in `dashguard/tiers.py` (one table,
generated into `docs/ARCHITECTURE.md`). For the hard tier at complexity 3: 8 bar categories, 4 line series, 12 x points, 6 status items,
5-6 table rows, and the optional 8th widget is always present (`extra_widget_p` 1.0, so every dashboard has 8 panels). Status values are
generated *borderline*: each item sits 0.2 to 0.2 + 4% of its threshold inside its band (`_borderline_value`, `_build_status`), still never on
a threshold. Table rows stay at 5-6 because with 8 panels every table sits in a one-row panel (cap 5 body rows).
Tests: `tests/scenario/test_scenario_hard_tier.py`.
