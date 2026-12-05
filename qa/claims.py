"""Claim check: every factual claim in a draft must be backed by a fact in memory.

Two layers:
  1. Deterministic: every number in the draft (prices, %, dates, counts) must
     appear in at least one fact. Cheap, can't be argued with.
  2. Model: lists the checkable claims and names the supporting fact id or null.
In MOCK mode only layer 1 runs.
"""
from __future__ import annotations

import re

from core import config, llm
from core.memory import Fact

NUM = re.compile(r"\d[\d,.]*%?")
BANNED_CLAIMS = re.compile(r"\b(organic|best\b[\w\s]{0,25}?\b(?:in|on)\s+(?:japan|tokyo|the world|town)|best (?:coffee|roaster)|no\.? ?1|number one|award[- ]winning|guaranteed)\b", re.I)


def _numbers_in(s: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in NUM.findall(s)}


def check(text: str, facts: list[Fact]) -> dict:
    # A number is supported if any fact in company memory has it (not only the retrieved ones).
    from core import memory
    fact_numbers = set()
    for f in list(facts) + memory.load_facts():
        fact_numbers |= _numbers_in(f.text)
    unsupported = []
    for n in sorted(_numbers_in(text)):
        if n and n not in fact_numbers:
            unsupported.append({"claim": f"number '{n}'", "why": "not in any fact", "layer": "numbers"})
    for m in BANNED_CLAIMS.finditer(text):
        unsupported.append({"claim": m.group(0), "why": "claim the brand may not make", "layer": "rules"})

    claims = []
    if not config.MOCK and facts:
        listing = "\n".join(f"[{f.id}] {f.text}" for f in facts)
        out = llm.chat_json([
            {"role": "system", "content": "You check marketing copy for unsupported factual claims. Reply in JSON."},
            {"role": "user", "content":
                "List every checkable factual claim in DRAFT: numbers, prices, dates, product features, origins, "
                "certifications, comparisons, guarantees, customer results. Opinions, tone and invitations are not claims.\n"
                "For each, give the id of the FACT that supports it, or null if no fact supports it.\n"
                'Return {"claims": [{"claim": "...", "fact_id": "..." or null}]}\n\n'
                f"FACTS:\n{listing}\n\nDRAFT:\n{text}"}], role="claims", temperature=0)
        claims = out.get("claims", []) if isinstance(out, dict) else []
        for c in claims:
            if not c.get("fact_id"):
                unsupported.append({"claim": c.get("claim", ""), "why": "no supporting fact", "layer": "model"})
    return {"claims": claims, "unsupported": unsupported}
