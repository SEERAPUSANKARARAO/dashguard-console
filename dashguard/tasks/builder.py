"""``build_group``: all tasks derived from one base scenario."""
from __future__ import annotations

from typing import Optional

import numpy as np

from dashguard.faults import FaultNotApplicable, applicable, inject_fault
from dashguard.models import (
    AUDIT_QUESTION,
    THEME_NAMES,
    BarChart,
    DashboardSpec,
    FaultRecord,
    FaultType,
    Task,
    TaskDraft,
)

from dashguard.tiers import STANDARD, get_tier

from . import audit as audit_mod
from .probes import TEMPLATES, ProbeDraft, ProbeTemplate

_SALT_FAULT, _SALT_PROBE, _SALT_SELECT, _SALT_STYLE, _SALT_TASK = 9001, 5003, 5011, 7019, 3001


def _rng(seed: int, *salt: int) -> np.random.Generator:
    return np.random.default_rng([int(seed) % (1 << 62), *salt])


def nolabels_variant(spec: DashboardSpec) -> DashboardSpec:
    """Copy with value labels hidden on every bar chart and spec_id ``<id>-nolabels``."""
    out = spec.model_copy(deep=True)
    out.spec_id = f"{spec.spec_id}-nolabels"
    for w in out.widgets:
        if isinstance(w, BarChart):
            w.show_value_labels = False
    return out


def _image_path(spec: DashboardSpec) -> str:
    return f"images/{spec.spec_id}.png"


def _base_meta(spec: DashboardSpec, domain: str, complexity: int, tier: str = STANDARD) -> dict:
    meta = {"domain": domain, "complexity": complexity, "theme": spec.theme.name, "n_widgets": len(spec.widgets)}
    if tier != STANDARD:  # standard tasks carry no tier key (byte-identical standard dataset)
        meta["tier"] = tier
    return meta


def _audit_draft(group_id: str, variant: str, spec: DashboardSpec, fault: Optional[FaultRecord],
                 caps_type: FaultType, magnitude: float, domain: str, complexity: int, seed: int,
                 extra: dict, tier: str = STANDARD) -> TaskDraft:
    """``caps_type``/``magnitude`` describe the group's fault (a clean twin is difficult for the same
    reason its faulty counterpart is); ``fault`` is the record actually present in ``spec``."""
    shown_type = fault.fault_type if fault is not None else FaultType.NONE
    task = Task(
        task_id=f"{group_id}-{variant}-audit",
        family="audit",
        probe_type=None,
        capabilities=list(audit_mod.AUDIT_CAPABILITIES[caps_type]),
        difficulty=audit_mod.audit_difficulty(caps_type, magnitude, complexity),
        question=AUDIT_QUESTION,
        answer=audit_mod.audit_answer(spec, fault),
        spec_id=spec.spec_id,
        image_path=_image_path(spec),
        fault=fault,
        group_id=group_id,
        variant=variant,
        visual_dependence=audit_mod.audit_visual_dependence(shown_type),
        seed=seed,
        meta={**_base_meta(spec, domain, complexity, tier), **extra},
    )
    return TaskDraft(task=task, spec=spec.model_copy(deep=True))


def _probe_candidates(group_seed: int, clean: DashboardSpec, base: DashboardSpec,
                      fault: Optional[FaultRecord], complexity: int, tier: str = STANDARD
                      ) -> dict[int, tuple[ProbeDraft, str, DashboardSpec]]:
    """For each template index: (draft, source label, spec to render) or absent if unavailable.

    On a faulty group the source spec is the faulty one 40% of the time (only when the probed widget
    is not the fault-affected one) and the clean twin otherwise, falling back to the other source."""
    out: dict[int, tuple[ProbeDraft, str, DashboardSpec]] = {}
    for t, tpl in enumerate(TEMPLATES):
        pick = _rng(group_seed, _SALT_PROBE, t, 0)
        if fault is None:
            sources = [("clean", clean, set())]
        else:
            affected = {fault.widget_id} if fault.widget_id else set()
            faulty_src = ("faulty", base, affected)
            clean_src = ("clean_twin", clean, set())
            sources = [faulty_src, clean_src] if pick.random() < 0.4 else [clean_src, faulty_src]
        for attempt, (label, src, excluded) in enumerate(sources):
            view = nolabels_variant(src) if tpl.needs_nolabels else src
            draft = tpl.fn(view, _rng(group_seed, _SALT_PROBE, t, attempt + 1), excluded, complexity, tier)
            if draft is not None:
                out[t] = (draft, label, view)
                break
    return out


def _select_probes(group_seed: int, avail: list[int], n_probes: int) -> list[int]:
    """Weighted sample without replacement. A window of templates that rotates with the seed gets
    triple weight, so consecutive group seeds cycle through all templates while staying random."""
    if n_probes <= 0 or not avail:
        return []
    n_t = len(TEMPLATES)
    offset = (group_seed * n_probes) % n_t
    w = np.array([3.0 if (t - offset) % n_t < 2 * n_probes else 1.0 for t in avail])
    pick = _rng(group_seed, _SALT_SELECT).choice(len(avail), size=min(n_probes, len(avail)),
                                                 replace=False, p=w / w.sum())
    return [avail[int(i)] for i in pick]


def build_group(group_seed: int, fault_type: FaultType, domain: str, complexity: int, theme: str,
                n_probes: int = 2, restyle: bool = False, tier: str = STANDARD) -> list[TaskDraft]:
    """All tasks of one base scenario (see docs/ARCHITECTURE.md and dashguard/tasks/README.md).

    Order: base audit, clean-twin audit (faulty groups), restyled audit (``restyle``), probes.
    ``tier`` ("standard" or "hard", see dashguard/tiers.py) selects scenario density, fault and probe
    knobs; non-standard tasks carry ``meta["tier"]``. Raises ``FaultNotApplicable`` if the generated
    spec cannot host ``fault_type``."""
    get_tier(tier)
    from dashguard.scenario import generate_spec  # lazy: scenario is developed separately
    from dashguard.scenario import restyle as scenario_restyle

    ft = FaultType(fault_type)
    gid = f"g{group_seed}"
    # the standard call keeps the pre-tier signature (older scenario stand-ins in tests take 4 arguments)
    clean = (generate_spec(group_seed, domain, complexity, theme) if tier == STANDARD
             else generate_spec(group_seed, domain, complexity, theme, tier=tier))
    if ft is FaultType.NONE:
        base, fault = clean, None
    else:
        if not applicable(clean, ft, tier):
            raise FaultNotApplicable(f"{ft.value} is not applicable to the spec generated for "
                                     f"seed={group_seed} domain={domain} complexity={complexity}")
        fault_seed = int(_rng(group_seed, _SALT_FAULT).integers(1, 2**31 - 1))
        base, fault = inject_fault(clean, ft, fault_seed, tier)

    drafts: list[TaskDraft] = []
    link = {"fault_type": ft.value}
    mag = fault.magnitude if fault is not None else 0.0
    drafts.append(_audit_draft(gid, "base", base, fault, ft, mag, domain, complexity, group_seed,
                               {**link, "clean_twin_spec_id": clean.spec_id if fault else None}, tier))
    if fault is not None:
        drafts.append(_audit_draft(gid, "clean_twin", clean, None, ft, mag, domain, complexity, group_seed,
                                   {**link, "faulty_spec_id": base.spec_id}, tier))
    if restyle:
        style = _rng(group_seed, _SALT_STYLE)
        themes = [t for t in THEME_NAMES if t != base.theme.name]
        new_theme = themes[int(style.integers(len(themes)))]
        rs = scenario_restyle(base, new_theme, style_seed=int(style.integers(1, 10_000)),
                              new_spec_id=f"{base.spec_id}-restyle-{new_theme}")
        drafts.append(_audit_draft(gid, "restyled", rs, fault, ft, mag, domain, complexity, group_seed,
                                   {**link, "base_spec_id": base.spec_id, "restyle_theme": new_theme}, tier))

    cands = _probe_candidates(group_seed, clean, base, fault, complexity, tier)
    for k, t in enumerate(_select_probes(group_seed, sorted(cands), n_probes)):
        draft, source, view = cands[t]
        tpl: ProbeTemplate = TEMPLATES[t]
        task = Task(
            task_id=f"{gid}-probe{k}-{tpl.name}",
            family="probe",
            probe_type=tpl.name,
            capabilities=list(draft.capabilities),
            difficulty=draft.difficulty,
            question=draft.question,
            answer=draft.answer,
            spec_id=view.spec_id,
            image_path=_image_path(view),
            fault=fault if source == "faulty" else None,
            group_id=gid,
            variant="base",
            visual_dependence=draft.visual_dependence,
            seed=int(_rng(group_seed, _SALT_TASK, k).integers(1, 2**31 - 1)),
            meta={**_base_meta(view, domain, complexity, tier), "widget_id": draft.widget_id, "probe_on": source,
                  "spec_variant": "nolabels" if tpl.needs_nolabels else "full", "group_fault_type": ft.value,
                  **draft.meta},
        )
        drafts.append(TaskDraft(task=task, spec=view.model_copy(deep=True)))
    return drafts
