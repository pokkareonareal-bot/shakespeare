"""What each deployed agent knows and learns from, for the Agents page."""
from __future__ import annotations

from core import learning, memory, registry, runtime

from . import workspace

NOTES_MARK = "Audition notes to avoid repeating:"


def detail() -> dict:
    reg, all_facts, hist = registry.load(), memory.load_facts(), workspace.history()
    agents = []
    for name, entry in reg.items():
        try:
            m = registry.load_module(name)
        except FileNotFoundError:
            continue
        spec, signal = m["spec"], runtime.signal_for(m["spec"])
        tags = set(spec.get("fact_tags") or [])
        facts = [f.__dict__ for f in all_facts if tags & set(f.tags)]
        eng = learning.engagement_rows(name)
        ex = learning.exemplars(name, signal)
        ex_texts = {e["text"] for e in ex}
        posts = sorted(({"text": r["text"], "impressions": r["sent"], "engagements": r["positive"],
                         "per_1k": round(r["positive"] / r["sent"] * 1000, 1) if r["sent"] else 0,
                         "example": r["text"] in ex_texts} for r in eng), key=lambda p: -p["per_1k"])
        pairs = [{"z": p["z"], "weight": p["weight"], "winner": p["winner"]["text"], "loser": p["loser"]["text"]}
                 for p in learning.engagement_pairs(eng)]
        edits = [{"original": r["original"], "edited": r["edited"], "changed": round(r.get("changed", 0) * 100),
                  "example": r["edited"] in ex_texts} for r in reversed(learning.edit_rows(name))]
        lessons = []
        if NOTES_MARK in m["template"]:
            lessons = [l[2:].strip() for l in m["template"].split(NOTES_MARK, 1)[1].splitlines() if l.startswith("- ")]
        mine = [h for h in hist if h.get("agent") == name]
        agents.append({
            "name": name, "title": entry.get("title"), "version": entry.get("version"), "channel": spec.get("channel"),
            "task": spec.get("task"), "metric": spec.get("metric"), "signal": signal,
            "deployed_at": entry.get("deployed_at"), "review": entry.get("review") or {},
            "test": entry.get("audition") or {}, "rules": spec.get("brand_rules", {}),
            "fact_tags": sorted(tags), "facts": facts, "posts": posts, "pairs": pairs, "edits": edits,
            "examples": ex, "lessons": lessons,
            "generated": len(mine), "approved": sum(1 for h in mine if h.get("status") == "approved"),
            "passed": sum(1 for h in mine if h.get("passed")),
            "adapter": {"trained": False, "pairs_ready": len(pairs) + len(edits)},
        })
    return {"memory": memory.backend(), "agents": agents}
