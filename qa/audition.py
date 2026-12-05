"""The audition (Stage 4: Testing & QA). A musician only gets a seat if it
beats the plain model on the same briefs with the same facts.

Pass = mean slop <= quality_bar.max_slop
       AND mean slop < baseline mean slop
       AND unsupported claims <= quality_bar.max_unsupported_claims
       AND no brand-rule violations
Fail = notes go back to the build agent.
"""
from __future__ import annotations

from core import config, memory, runtime
from core.events import emit

from . import claims, rules, slop


def _judge(text: str, facts, spec) -> dict:
    s = slop.score(text)
    c = claims.check(text, facts)
    v = rules.check(text, spec)
    return {"text": text, "slop": s["score"], "slop_eqbench_lists": s["score_eqbench_lists"],
            "hits": s["hits"], "unsupported": c["unsupported"], "violations": v}


def audition(name: str, module: dict, run_id: str | None = None, n_briefs: int | None = None) -> dict:
    spec = module["spec"]
    bar = spec.get("quality_bar", {})
    max_slop = bar.get("max_slop", 20)
    max_unsup = bar.get("max_unsupported_claims", 0)
    briefs = spec.get("test_briefs", [])[: n_briefs or config.AUDITION_BRIEFS]
    emit(run_id, "audition", "start", f"Auditioning '{name}' on {len(briefs)} test briefs vs plain model")

    rows = []
    for b in briefs:
        out = runtime.run_module(name, b, n=1, run_id=None, module=module)
        facts = out["facts"]
        ours = _judge(out["drafts"][0], facts, spec)
        base = _judge(runtime.run_baseline(spec, b, facts), facts, spec)
        rows.append({"brief": b, "ours": ours, "baseline": base})
        emit(run_id, "audition", "compare", b, data={"brief": b, "ours": ours, "baseline": base,
                                                      "messages": out["messages"]})

    def mean(xs):
        return round(sum(xs) / max(len(xs), 1), 1)

    ours_slop = mean([r["ours"]["slop"] for r in rows])
    base_slop = mean([r["baseline"]["slop"] for r in rows])
    unsup = sum(len(r["ours"]["unsupported"]) for r in rows)
    base_unsup = sum(len(r["baseline"]["unsupported"]) for r in rows)
    viol = [v for r in rows for v in r["ours"]["violations"]]

    notes = []
    if ours_slop > max_slop:
        notes.append(f"Mean slop {ours_slop} is above the bar of {max_slop}.")
    if ours_slop >= base_slop:
        notes.append(f"Slop {ours_slop} does not beat the plain model ({base_slop}).")
    words = sorted({h["text"] for r in rows for h in r["ours"]["hits"]})
    if words:
        notes.append("Remove these slop words/patterns: " + ", ".join(words[:15]) + ".")
    for r in rows:
        for u in r["ours"]["unsupported"]:
            notes.append(f"Unsupported claim: {u['claim']} ({u['why']}).")
    for v in sorted(set(viol)):
        notes.append(f"Rule broken: {v}.")

    passed = (ours_slop <= max_slop and ours_slop < base_slop and unsup <= max_unsup and not viol)
    report = {"module": name, "passed": passed, "slop": ours_slop, "baseline_slop": base_slop,
              "unsupported_claims": unsup, "baseline_unsupported_claims": base_unsup,
              "violations": len(viol), "briefs": len(rows), "notes": notes}
    emit(run_id, "audition", "done" if passed else "fail",
         f"{'PASS' if passed else 'FAIL'}: slop {ours_slop} vs plain model {base_slop}, "
         f"unsupported claims {unsup} vs {base_unsup}", detail="\n".join(notes), data=report)
    return report
