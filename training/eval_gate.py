"""Eval gate: a new adapter is promoted only if it is no worse than the current
one on quality, and rolled back otherwise. Outcome data then decides between
promoted versions in live traffic (bandit), which is the real test.

Inputs: two JSONL files of outputs on the module's fixed eval briefs
  {"brief_id", "text"}   (one per brief; same briefs for both)

Checks
  slop          mean slop score must not rise by more than 1 point
  claims        zero unsupported claims
  diversity     distinct-2 must stay >= 90% of current (guards against mode collapse)
  voice         mean sentence length within 25% of current (guards against voice drift)

  python -m training.eval_gate --module cold-sales-email --version v2 \
      --current outputs_v1.jsonl --candidate outputs_v2.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from core import memory
from qa import claims, slop

ADAPTERS = Path(__file__).parent / "adapters.json"


def distinct2(texts: list[str]) -> float:
    grams, total = set(), 0
    for t in texts:
        w = re.findall(r"[a-z']+", t.lower())
        g = list(zip(w, w[1:]))
        grams |= set(g)
        total += len(g)
    return len(grams) / max(total, 1)


def sent_len(texts: list[str]) -> float:
    sents = [s for t in texts for s in re.split(r"[.?!]\s+", t) if s.strip()]
    return sum(len(s.split()) for s in sents) / max(len(sents), 1)


def measure(texts: list[str]) -> dict:
    facts = memory.load_facts()
    return {"slop": round(sum(slop.score(t)["score"] for t in texts) / max(len(texts), 1), 2),
            "unsupported": sum(len(claims.check(t, facts)["unsupported"]) for t in texts),
            "distinct2": round(distinct2(texts), 3), "sentence_len": round(sent_len(texts), 1)}


def gate(cur: dict, cand: dict) -> tuple[bool, list[str]]:
    reasons = []
    if cand["slop"] > cur["slop"] + 1:
        reasons.append(f"slop rose {cur['slop']} -> {cand['slop']}")
    if cand["unsupported"] > 0:
        reasons.append(f"{cand['unsupported']} unsupported claims")
    if cand["distinct2"] < 0.9 * cur["distinct2"]:
        reasons.append(f"diversity fell {cur['distinct2']} -> {cand['distinct2']}")
    if abs(cand["sentence_len"] - cur["sentence_len"]) > 0.25 * cur["sentence_len"]:
        reasons.append(f"voice drift: sentence length {cur['sentence_len']} -> {cand['sentence_len']}")
    return (not reasons), reasons


def load(path: str) -> list[str]:
    return [json.loads(l)["text"] for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--current", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--signal", default="edits", choices=["edits", "engagement"])
    args = ap.parse_args()
    cur, cand = measure(load(args.current)), measure(load(args.candidate))
    ok, reasons = gate(cur, cand)
    print("current  ", cur)
    print("candidate", cand)
    print("PROMOTE" if ok else "ROLL BACK: " + "; ".join(reasons))

    reg = json.loads(ADAPTERS.read_text(encoding="utf-8")) if ADAPTERS.exists() else {}
    hist = reg.setdefault(args.signal, {"versions": []})
    hist["versions"].append({"version": args.version, "module": args.module,
                             "status": "promoted" if ok else "rolled_back",
                             "note": "passed gate" if ok else "; ".join(reasons), "metrics": cand,
                             "simulated": False})
    ADAPTERS.write_text(json.dumps(reg, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
