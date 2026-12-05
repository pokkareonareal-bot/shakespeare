"""The test (Stage 4: Testing & QA). An agent is only deployed if its drafts
on the spec's test briefs clear the quality bar.

Pass = mean slop <= quality_bar.max_slop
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
    emit(run_id, "audition", "start", f"Testing '{name}' on {len(briefs)} test briefs")

    rows = []
    for b in briefs:
        out = runtime.run_module(name, b, n=1, run_id=None, module=module)
        facts = out["facts"]
        ours = _judge(out["drafts"][0], facts, spec)
        rows.append({"brief": b, "ours": ours})
        emit(run_id, "audition", "compare", b, data={"brief": b, "ours": ours, "messages": out["messages"]})

    def mean(xs):
        return round(sum(xs) / max(len(xs), 1), 1)

    ours_slop = mean([r["ours"]["slop"] for r in rows])
    base_slop, base_unsup = None, None  # no plain-model baseline; drafts are judged on the bar
    unsup = sum(len(r["ours"]["unsupported"]) for r in rows)
    viol = [v for r in rows for v in r["ours"]["violations"]]

    notes = []
    if ours_slop > max_slop:
        notes.append(f"Mean slop {ours_slop} is above the bar of {max_slop}.")
    words = sorted({h["text"] for r in rows for h in r["ours"]["hits"]})
    if words:
        notes.append("Remove these slop words/patterns: " + ", ".join(words[:15]) + ".")
    for r in rows:
        for u in r["ours"]["unsupported"]:
            notes.append(f"Unsupported claim: {u['claim']} ({u['why']}).")
    for v in sorted(set(viol)):
        notes.append(f"Rule broken: {v}.")

    passed = (ours_slop <= max_slop and unsup <= max_unsup and not viol)
    report = {"module": name, "passed": passed, "slop": ours_slop, "baseline_slop": base_slop,
              "unsupported_claims": unsup, "baseline_unsupported_claims": base_unsup,
              "violations": len(viol), "briefs": len(rows), "notes": notes}
    emit(run_id, "audition", "done" if passed else "fail",
         f"{'PASS' if passed else 'FAIL'}: slop {ours_slop} (bar {max_slop}), "
         f"unsupported claims {unsup}, rule breaks {len(viol)}", detail="\n".join(notes), data=report)
    return report
