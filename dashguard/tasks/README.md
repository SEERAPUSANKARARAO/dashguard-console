# dashguard.tasks

`build_group(group_seed, fault_type, domain, complexity, theme, n_probes=2, restyle=False) -> list[TaskDraft]`
builds every task derived from one scenario. A `TaskDraft` is `(Task, exact DashboardSpec to render)`.
`scenario.generate_spec` / `restyle` are imported lazily inside the function.

Order and ids (`group_id = f"g{group_seed}"`; **`group_seed` must be unique per group**, otherwise task ids collide):

| task | `task_id` | spec |
|---|---|---|
| base audit | `g7-base-audit` | faulty spec (clean spec if `NONE`) |
| clean twin audit (faulty groups) | `g7-clean_twin-audit` | the clean spec, `spec_id` = scenario's own id |
| restyled audit (`restyle=True`) | `g7-restyled-audit` | base spec via `scenario.restyle`, other theme, id `<base>-restyle-<theme>` |
| probes | `g7-probe{k}-{probe_type}` | clean twin (60%) or the faulty spec (40%) if the probed widget is untouched; bar probes use `<id>-nolabels` |

Specs with identical content share `spec_id` (and `images/<spec_id>.png`): dedupe renders by `spec_id`. Faulty specs are `<clean id>-<fault>`.
Probes always have `variant="base"`; `meta["probe_on"]` is `faulty | clean_twin | clean`, `Task.fault` is set only when the probe spec is the faulty one.
Not-applicable cases raise `dashguard.faults.FaultNotApplicable` (e.g. status/legend faults at complexity 1): pre-check with `faults.applicable`.

Audit: `question = models.AUDIT_QUESTION`, `AnswerKind.AUDIT`, `AuditTruth` with the exact title (+ `widget_aliases` such as the title without a
trailing "(unit)"), element, `visual_dependence` from `FAULT_VISUAL_DEPENDENCE`. Clean twins carry the capability tags and difficulty of their
faulty counterpart. Clean (`NONE`) tasks have `fault=None`.

## Probe templates (`probes.py`; truth in `truth.py`, pure Python, from drawn values only)
`read_kpi`, `table_lookup`, `table_argmax` (highest/lowest), `table_count_above`, `bar_read_value`, `bar_argmax` (tallest/shortest), `bar_compare`,
`line_peak` (highest/lowest), `line_value_at`, `line_series_colour`, `status_count`, `status_colour_of` (12). Probe types in one group are distinct;
selection is a weighted sample without replacement whose window rotates with the seed, so consecutive seeds cycle through all templates.

**Unambiguity guarantees** (a template returns None instead of emitting a doubtful task): top-2 gap of bars/line points >= 8% of the axis range
(ties rejected); bar_compare pairs differ by >= 8.4%, target gap drawn from 8..35% (controls difficulty); table argmax gap >= 2% relative;
table_count_above threshold >= 3% of the column range away from every cell; line_value_at probes only points >= 6% of the range away from the other
series; titles, categories, row/column labels, series names, x labels and status item names used in a question must be unique; KPI/table text
with magnitude suffixes ("1.2M") is skipped. Extremes (max vs min) are chosen at random and interior answers are preferred, so sorted charts do not
make "first category" a winning shortcut.
**Tolerances**: NUMBER readings from geometry 6% of the axis range; exact text readings `10^-(decimals+1)`; COUNT `0.0`.
**Visual dependence**: text for read_kpi/table_*; visual for bar/line/colour templates (downgraded to `mixed` when another panel prints the same
numbers, detected by `leaks_via_text`; clean charts are preferred); **`mixed` for status_*, because the printed value + rule text let a text-only solver
derive the light colour** (flip in `probes.VISUAL_DEPENDENCE` if you disagree). Colour answers come from the series colour (end label / line), never the
legend swatch; names via `dashguard.render.palette` (fallback table in `_palette.py`).
Difficulty 1..5 from gap size, number of items and complexity.

Tests: `python3 -m pytest tests/tasks` (fixtures in `tests/tasks/fixtures.py`; `test_integration_scenario.py` sweeps the real scenario).

## Hard tier (`build_group(..., tier="hard")`)
`tier` defaults to `"standard"` (same ids, same random streams, same tasks). A hard task carries `meta["tier"] == "hard"`; standard tasks have no
tier key. Hard probes (`ProbeKnobs` in `dashguard/tiers.py`): top-2 gap >= 6% of the axis range for `bar_argmax`, `bar_compare` and `line_peak`
(instances with a gap below 12% are preferred), NUMBER tolerance 5% (`bar_read_value`, `line_value_at`), `table_argmax` relative gap >= 1%,
`table_count_above` margin >= 2% of the column range, `bar_compare` target gap at most 18% of the axis range. The CLI default for the hard
tier is 8 groups per fault type, 8 clean groups, 1 probe per group (about 150 tasks); truth functions are unchanged.
Tests: `tests/tasks/test_hard_tier.py`.
