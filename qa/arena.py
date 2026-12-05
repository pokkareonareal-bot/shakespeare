"""Head-to-head: our own drafts compete against each other.

A match between the current champion and a challenger is decided by:
  1. the test suite: fewer failing tests wins (deterministic)
  2. a tie goes to a pairwise judge that compares both drafts on the same
     5 WritingBench criteria for this request. Order is randomized to
     reduce position bias.
"""
from __future__ import annotations

import json
import random

from core import config, llm

PAIRWISE = """Two responses were written for the same query. Judge which one better satisfies the criteria.
Be strict: prefer specific, factual, natural writing over generic or hyped writing; length is not quality.

** Criteria **
{criteria}

** Query **
{query}

** Response 1 **
{r1}

** Response 2 **
{r2}

Return JSON only: {{"winner": 1 or 2, "reason": "one sentence"}}"""


def match(champ: dict, chal: dict, query: str, criteria: list[dict]) -> dict:
    """Returns {"winner": "champion"|"challenger", "how": "tests"|"judge", "reason": str}."""
    if champ["failed"] != chal["failed"]:
        w = "champion" if champ["failed"] < chal["failed"] else "challenger"
        loser = chal if w == "champion" else champ
        winner = champ if w == "champion" else chal
        return {"winner": w, "how": "tests",
                "reason": f"fails {winner['failed']} test{'s' if winner['failed'] != 1 else ''} vs {loser['failed']}"}
    if config.MOCK:
        w = "champion" if champ["slop"] <= chal["slop"] else "challenger"
        return {"winner": w, "how": "judge", "reason": "mock: lower slop"}
    flip = random.random() < 0.5
    r1, r2 = (chal, champ) if flip else (champ, chal)
    crit = "\n".join(f"- {c.get('name')}: {c.get('criteria_description', '')}" for c in criteria)
    out = llm.chat_json([{"role": "user", "content": PAIRWISE.format(
        criteria=crit, query=query, r1=r1["text"], r2=r2["text"])}], role="pairwise", temperature=0)
    pick = int(out.get("winner", 1)) if isinstance(out, dict) else 1
    picked = r1 if pick == 1 else r2
    return {"winner": "champion" if picked is champ else "challenger", "how": "judge",
            "reason": (out.get("reason", "") if isinstance(out, dict) else "")[:240]}
