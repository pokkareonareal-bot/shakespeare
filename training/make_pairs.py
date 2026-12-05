"""Outcomes -> preference pairs for DPO.

Input: outcome rows from randomized tests (one row per sent variant):
  {"module", "brief_id", "brief", "variant", "text", "sent", "positive"}
Output: training/pairs.jsonl in TRL's conversational preference format:
  {"prompt": [...messages], "chosen": [{"role": "assistant", ...}],
   "rejected": [{"role": "assistant", ...}], "weight": 0..1, "z": ...}

Safeguards (from the plan):
  - only randomized tests (no selection bias)
  - a pair is kept only when the winner is significantly better (one-sided z >= 1.64)
  - confidence weight from z; trainer repeats high-confidence pairs
  - the winner must pass the claim check and slop bar, so we never train on
    clickbait or invented facts that happened to get replies

Writer edits (emails, documents): the writer's edited version is "chosen",
the agent's draft is "rejected". Edits are the strongest signal we get
(preference: writer-edited > model-edited > model-generated).

Social posts (engagement): log impressions and likes for two or more posts
written for the same brief. When one post's engagement rate is significantly
higher (z >= 1.64), it becomes "chosen" and the other "rejected". The pair's
weight grows with the evidence, so more engagements move the LoRA more.

  python -m training.make_pairs training/outcomes_simulated.jsonl
  python -m training.make_pairs --edits training/feedback/edits.jsonl
  python -m training.make_pairs --engagement training/feedback/engagement.jsonl
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from core import memory, registry, runtime
from qa import claims, slop

OUT = Path(__file__).parent / "pairs.jsonl"
MAX_SLOP = 20


def z_score(k1: int, n1: int, k2: int, n2: int) -> float:
    p1, p2 = k1 / n1, k2 / n2
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) or 1e-9
    return (p1 - p2) / se


def prompt_for(module: str, brief: str) -> list[dict]:
    try:
        m = registry.load_module(module)
        facts, _ = memory.search(brief + " " + m["spec"].get("task", ""), tags=m["spec"].get("fact_tags"))
        return runtime.build_messages(m["spec"], m["template"], brief, facts)
    except FileNotFoundError:
        return [{"role": "user", "content": brief}]


def pairs_from_edits(path: str) -> int:
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    pairs = [{"prompt": prompt_for(r["module"], r["brief"]),
              "chosen": [{"role": "assistant", "content": r["edited"]}],
              "rejected": [{"role": "assistant", "content": r["original"]}],
              "weight": 1.0, "source": "writer_edit", "module": r["module"]}
             for r in rows if r.get("changed", 0) > 0.02]
    out = OUT.with_name("pairs_edits.jsonl")
    out.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in pairs), encoding="utf-8")
    print(f"{len(rows)} edits -> {len(pairs)} pairs -> {out}")
    return len(pairs)


def pairs_from_engagement(path: str) -> int:
    from core import learning
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    facts = memory.load_facts()
    pairs, skipped = [], defaultdict(int)
    for p in learning.engagement_pairs(rows):
        w, l = p["winner"], p["loser"]
        if slop.score(w["text"])["score"] > MAX_SLOP:
            skipped["winner too sloppy"] += 1
            continue
        if claims.check(w["text"], facts)["unsupported"]:
            skipped["winner has unsupported claims"] += 1
            continue
        pairs.append({"prompt": prompt_for(p["module"], p["brief"]),
                      "chosen": [{"role": "assistant", "content": w["text"]}],
                      "rejected": [{"role": "assistant", "content": l["text"]}],
                      "weight": p["weight"], "z": p["z"], "source": "engagement", "module": p["module"],
                      "winner_rate": round(w["positive"] / w["sent"], 4), "loser_rate": round(l["positive"] / l["sent"], 4)})
    out = OUT.with_name("pairs_engagement.jsonl")
    out.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in pairs), encoding="utf-8")
    print(f"{len(rows)} engagement results -> {len(pairs)} weighted pairs -> {out}")
    for k, v in skipped.items():
        print(f"  skipped {v}: {k}")
    return len(pairs)


def main(path: str) -> None:
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    rows = [r for r in rows if r.get("randomized", False)]
    facts = memory.load_facts()
    groups = defaultdict(list)
    for r in rows:
        groups[(r["module"], r["brief_id"])].append(r)

    pairs, skipped = [], defaultdict(int)
    for (module, _), vs in groups.items():
        for a, b in itertools.permutations(vs, 2):
            z = z_score(a["positive"], a["sent"], b["positive"], b["sent"])
            if z < 1.64:
                continue
            if slop.score(a["text"])["score"] > MAX_SLOP:
                skipped["winner too sloppy"] += 1
                continue
            if claims.check(a["text"], facts)["unsupported"]:
                skipped["winner has unsupported claims"] += 1
                continue
            pairs.append({"prompt": prompt_for(module, a["brief"]),
                          "chosen": [{"role": "assistant", "content": a["text"]}],
                          "rejected": [{"role": "assistant", "content": b["text"]}],
                          "weight": round(min(1.0, z / 3), 2), "z": round(z, 2),
                          "module": module, "brief_id": a["brief_id"]})
    OUT.write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in pairs) + "\n", encoding="utf-8")
    print(f"{len(rows)} randomized rows -> {len(pairs)} pairs -> {OUT}")
    for k, v in skipped.items():
        print(f"  skipped {v}: {k}")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--edits":
        pairs_from_edits(sys.argv[2])
    elif len(sys.argv) > 2 and sys.argv[1] == "--engagement":
        pairs_from_engagement(sys.argv[2])
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).parent / "outcomes_simulated.jsonl"))
