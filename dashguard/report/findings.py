"""Auto-generated findings: templated sentences strictly derived from the metrics.

Every sentence quotes its own n and 95% Wilson interval. A comparison is only called a difference
when the intervals do not overlap; otherwise the sentence says they overlap and nothing is claimed.
Only real models and baselines are used here; mock runs never enter (``RunData.runs`` excludes them).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from dashguard.report.data import RunData, RunEntry, wilson
from dashguard.report.describe import capability_label, fault_label

MIN_N = 3  # a fault family / capability needs at least this many tasks to be ranked


@dataclass
class Finding:
    text: str
    group: str  # "Benchmark quality" | model name | "Visual dependence" | "Baselines"


def norm(e: Optional[dict]) -> Optional[dict]:
    """Unify accuracy entries (accuracy/correct) and rate entries (rate/k) from metrics.json."""
    if not e:
        return None
    rate = e.get("accuracy", e.get("rate"))
    if rate is None or not e.get("n"):
        return None
    k = e.get("correct", e.get("k"))
    return {"rate": rate, "ci_low": e.get("ci_low"), "ci_high": e.get("ci_high"), "n": e["n"], "k": k}


def ci_text(e: dict) -> str:
    """'75% (38/51, 95% CI 61-84%)'; n is the denominator (or 'n=51' when the count is unknown)."""
    lo, hi = e.get("ci_low"), e.get("ci_high")
    parts = [f"{e['k']}/{e['n']}" if e.get("k") is not None else f"n={e['n']}"]
    if lo is not None and hi is not None:
        parts.append(f"95% CI {100 * lo:.0f}–{100 * hi:.0f}%")
    return f"{100 * e['rate']:.0f}% ({', '.join(parts)})"


def overlaps(a: dict, b: dict) -> bool:
    return a["ci_low"] <= b["ci_high"] and b["ci_low"] <= a["ci_high"]


def compare_phrase(a: dict, b: dict, a_name: str, b_name: str) -> str:
    if overlaps(a, b):
        return f"the 95% intervals of {a_name} and {b_name} overlap, so no difference is established"
    return (f"the 95% intervals do not overlap, with {a_name} {'higher' if a['rate'] > b['rate'] else 'lower'} "
            f"than {b_name}")


def _entries(block: dict, key: str) -> dict[str, dict]:
    out = {}
    for k, v in (block.get(key) or {}).items():
        n = norm(v)
        if n:
            out[k] = n
    return out


def _extremes(ranked: list[tuple[str, dict]], label) -> tuple[str, dict, str, dict, bool]:
    """Best and worst entries of a ranked list; names of all tied entries are joined (ties are stated)."""
    top = [k for k, e in ranked if e["rate"] == ranked[0][1]["rate"]]
    low = [k for k, e in ranked if e["rate"] == ranked[-1][1]["rate"]]
    tied = len(top) > 1 or len(low) > 1
    def nm(ks: list[str]) -> str:
        names = [label(k) for k in ks]
        text = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return text + (" (tied)" if len(ks) > 1 else "")
    return nm(top), ranked[0][1], nm(low), ranked[-1][1], tied


def _rank(entries: dict[str, dict], skip: tuple[str, ...] = ()) -> list[tuple[str, dict]]:
    items = [(k, e) for k, e in entries.items() if k not in skip and e["n"] >= MIN_N]
    return sorted(items, key=lambda kv: (-kv[1]["rate"], kv[0]))


def _model_findings(r: RunEntry, baselines: list[RunEntry]) -> list[Finding]:
    out: list[Finding] = []
    g = r.name
    ov = norm(r.overall)
    if ov:
        fam = _entries(r.block, "by_family")
        parts = [f"{f} tasks {ci_text(fam[f])}" for f in ("audit", "probe") if f in fam]
        s = f"{g} answered {ci_text(ov)} of all tasks correctly" + (f"; by family, {'; '.join(parts)}" if parts else "") + "."
        best_b = max((b for b in baselines if b.condition == "image" and norm(b.overall)),
                     key=lambda b: norm(b.overall)["rate"], default=None)
        if best_b:
            bn = norm(best_b.overall)
            s += (f" The strongest baseline, {best_b.name}, scored {ci_text(bn)}; "
                  f"{compare_phrase(ov, bn, g, 'the baseline')}.")
        out.append(Finding(s, g))

    ft = _entries(r.block, "by_fault_type")
    ranked = _rank(ft, skip=("none",))
    if len(ranked) >= 2 and ranked[0][1]["rate"] != ranked[-1][1]["rate"]:
        bn, be, wn, we, _ = _extremes(ranked, fault_label)
        out.append(Finding(
            f"Across fault families, {g} was most accurate on {bn}: {ci_text(be)}; and least accurate "
            f"on {wn}: {ci_text(we)}. {compare_phrase(be, we, 'the best family', 'the worst family').capitalize()}.", g))

    fpr = norm(r.get("clean_false_positive_rate"))
    if fpr:
        k = fpr["k"]
        if k == 0:
            out.append(Finding(
                f"{g} raised no false alarm on {fpr['n']} clean dashboards (false-positive rate 0%, "
                f"95% upper bound {100 * fpr['ci_high']:.0f}%).", g))
        else:
            out.append(Finding(
                f"{g} flagged {k} of {fpr['n']} clean dashboards as faulty (false-positive rate "
                f"{100 * fpr['rate']:.0f}%, 95% CI {100 * fpr['ci_low']:.0f}\u2013{100 * fpr['ci_high']:.0f}%).", g))

    loc = norm((r.get("localisation") or {}).get("given_detected"))
    if loc:
        out.append(Finding(
            f"Among faulty dashboards that {g} flagged, it named the right panel in {ci_text(loc)} of cases.", g))

    det = r.get("detection") or {}
    f = det.get("faulty") or {}
    if f.get("support"):
        pr = f"{100 * f['precision']:.0f}%" if f.get("precision") is not None else "undefined (never flagged)"
        rc = f"{100 * f['recall']:.0f}%" if f.get("recall") is not None else "undefined"
        out.append(Finding(
            f"Detection of faulty dashboards by {g}: precision {pr}, recall {rc} "
            f"(TP={det.get('tp')}, FP={det.get('fp')}, FN={det.get('fn')}, TN={det.get('tn')}; "
            f"n={det.get('n')} audit tasks).", g))

    sens = norm(r.get("relevant_change_sensitivity"))
    inv = norm(r.get("irrelevant_change_invariance"))
    bits = []
    if sens:
        bits.append(f"relevant-change sensitivity (faulty flagged and its clean twin passed) held for {ci_text(sens)} of pairs")
    if inv:
        bits.append(f"irrelevant-change invariance (same answer after a pure restyle) held for {ci_text(inv)} of pairs")
    if bits:
        out.append(Finding(f"For {g}: " + "; ".join(bits) + ".", g))

    caps = _rank(_entries(r.block, "by_capability"))
    if len(caps) >= 2 and caps[0][1]["rate"] != caps[-1][1]["rate"]:
        bn, be, wn, we, _ = _extremes(caps, capability_label)
        out.append(Finding(
            f"By capability, {g} was strongest at {bn}: {ci_text(be)}; and weakest at {wn}: {ci_text(we)}. "
            f"{compare_phrase(be, we, 'the strongest capability', 'the weakest').capitalize()}.", g))

    diff = _entries(r.block, "by_difficulty")
    if diff:
        def pooled(levels):
            k = sum(diff[l]["k"] for l in levels if l in diff and diff[l]["k"] is not None)
            n = sum(diff[l]["n"] for l in levels if l in diff)
            if not n:
                return None
            lo, hi = wilson(k, n)
            return {"rate": k / n, "ci_low": lo, "ci_high": hi, "n": n, "k": k}
        easy, hard = pooled(["1", "2"]), pooled(["4", "5"])
        if easy and hard:
            out.append(Finding(
                f"{g} scored {ci_text(easy)} on difficulty 1–2 tasks and {ci_text(hard)} on difficulty 4–5 tasks. "
                f"{compare_phrase(easy, hard, 'easy tasks', 'hard tasks').capitalize()}.", g))
    return out


def _visual_findings(models: list[RunEntry]) -> list[Finding]:
    out: list[Finding] = []
    by_ent: dict[str, dict[str, RunEntry]] = {}
    for r in models:
        by_ent.setdefault(r.entity, {})[r.condition] = r
    for ent, conds in sorted(by_ent.items()):
        img = conds.get("image")
        if not img:
            continue
        name = img.name
        for other in ("text_layer", "question_only"):
            o = conds.get(other)
            if not o:
                continue
            a, b = norm(img.get("by_family", "audit")), norm(o.get("by_family", "audit"))
            if a and b:
                lab = "the text layer without the image" if other == "text_layer" else "the question alone"
                out.append(Finding(
                    f"On audit tasks {name} scored {ci_text(a)} with the image and {ci_text(b)} with {lab}. "
                    f"{compare_phrase(a, b, 'the image', 'the no-image condition').capitalize()}.", "Visual dependence"))
        tl = conds.get("text_layer")
        if tl:
            fi, fo = _entries(img.block, "by_fault_type"), _entries(tl.block, "by_fault_type")
            gaps = [(k, fi[k], fo[k]) for k in fi if k in fo and k != "none" and fi[k]["n"] >= MIN_N and fo[k]["n"] >= MIN_N]
            if gaps:
                k, a, b = max(gaps, key=lambda t: (t[1]["rate"] - t[2]["rate"], t[0]))
                out.append(Finding(
                    f"Largest image-versus-text-layer gap for {name}: {fault_label(k)}, image {ci_text(a)} versus text layer "
                    f"{ci_text(b)}, a difference of {100 * (a['rate'] - b['rate']):.0f} percentage points; "
                    f"{compare_phrase(a, b, 'image', 'text layer')}.", "Visual dependence"))
                k2, a2, b2 = min(gaps, key=lambda t: (t[1]["rate"] - t[2]["rate"], t[0]))
                if k2 != k:
                    out.append(Finding(
                        f"Smallest image-versus-text-layer gap for {name}: {fault_label(k2)}, image {ci_text(a2)} versus "
                        f"text layer {ci_text(b2)}; {compare_phrase(a2, b2, 'image', 'text layer')}.", "Visual dependence"))
    return out


def _baseline_findings(baselines: list[RunEntry]) -> list[Finding]:
    out: list[Finding] = []
    for b in baselines:
        ov = norm(b.overall)
        det = b.get("detection") or {}
        if not ov:
            continue
        s = f"The no-model baseline {b.name.replace(' (baseline)', '')} scored {ci_text(ov)} overall"
        rec = (det.get("faulty") or {}).get("recall")
        if rec is not None and det.get("n"):
            s += f"; it detected {100 * rec:.0f}% of faulty dashboards"
        out.append(Finding(s + ".", "Baselines"))
    return out


def _quality_findings(rd: RunData) -> list[Finding]:
    out: list[Finding] = []
    if rd.validation:
        n = len(rd.validation)
        k = sum(r.passed for r in rd.validation.values())
        lo, hi = wilson(k, n)
        out.append(Finding(
            f"{k} of {n} generated tasks passed every error-level validation check "
            f"({100 * k / n:.0f}%, 95% CI {100 * lo:.0f}–{100 * hi:.0f}%); the rest were rejected, not shipped.",
            "Benchmark quality"))
    if rd.mutation:
        m = rd.mutation
        n, k = int(m.get("n_mutants", 0)), int(m.get("n_caught", 0))
        if n:
            lo, hi = wilson(k, n)
            sv = len(m.get("survivors") or [])
            out.append(Finding(
                f"The validators caught {k} of {n} deliberately corrupted tasks ({100 * k / n:.0f}%, 95% CI "
                f"{100 * lo:.0f}–{100 * hi:.0f}%); {sv} mutant(s) survived and are listed.", "Benchmark quality"))
    if rd.repro:
        r = rd.repro
        out.append(Finding(
            f"Rebuilding the dataset with seed {r.get('seed')} gave "
            + ("byte-identical tasks" if r.get("identical") else "DIFFERENT tasks")
            + f" and {r.get('image_hash_mismatches', 'n/a')} image hash mismatch(es) over {r.get('n_images', 'n/a')} images.",
            "Benchmark quality"))
    return out


def generate_findings(rd: RunData) -> list[Finding]:
    """All findings for the run, grouped; empty list when nothing has been evaluated or validated."""
    out = _quality_findings(rd)
    baselines = rd.baselines()
    models = rd.real_models()
    for r in models:
        if r.condition == "image":
            out += _model_findings(r, baselines)
    out += _visual_findings(models)
    out += _baseline_findings([b for b in baselines if b.condition == "image"])
    return out
