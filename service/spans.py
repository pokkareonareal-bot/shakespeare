"""Fact spans: which phrases in a draft state facts, and which memory fact backs each.
The UI underlines each span; hover shows the fact and its source, or 'not in memory'.

Live: the model returns exact quotes from the draft + a fact id (or null).
Mock / fallback: numbers and distinctive fact words, matched deterministically.
"""
from __future__ import annotations

import re

from core import config, llm
from core.memory import Fact

NUM = re.compile(r"\d[\d,.]*%?")


def _locate(text: str, quote: str, taken: list[tuple[int, int]]) -> tuple[int, int] | None:
    if not quote:
        return None
    for m in re.finditer(re.escape(quote), text, re.I):
        s, e = m.start(), m.end()
        if all(e <= a or s >= b for a, b in taken):
            return s, e
    return None


def _fallback(text: str, facts: list[Fact]) -> list[dict]:
    out, taken = [], []
    nums = {f.id: {x.replace(",", "").rstrip(".") for x in NUM.findall(f.text)} for f in facts}
    for m in NUM.finditer(text):
        n = m.group(0).replace(",", "").rstrip(".")
        fid = next((f.id for f in facts if n in nums[f.id]), None)
        out.append({"start": m.start(), "end": m.end(), "fact_id": fid})
        taken.append((m.start(), m.end()))
    for f in facts:  # proper nouns from facts (Nakameguro, Paperline...)
        for w in set(re.findall(r"\b[A-Z][a-z]{4,}\b", f.text)):
            loc = _locate(text, w, taken)
            if loc and w not in ("Office", "Tidepool", "Roasters", "Sales", "Coffee"):
                out.append({"start": loc[0], "end": loc[1], "fact_id": f.id})
                taken.append(loc)
    return out


def fact_spans(text: str, facts: list[Fact]) -> list[dict]:
    # A phrase is verified if any fact in company memory backs it, not only the retrieved ones.
    from core import memory
    seen = {f.id for f in facts}
    facts = list(facts) + [f for f in memory.load_facts() if f.id not in seen]
    by_id = {f.id: f for f in facts}
    if config.MOCK or not facts:
        spans = _fallback(text, facts)
    else:
        listing = "\n".join(f"[{f.id}] {f.text}" for f in facts)
        out = llm.chat_json([
            {"role": "system", "content": "You map factual phrases in a draft to the facts that support them. Reply in JSON."},
            {"role": "user", "content":
                "Find every short phrase in DRAFT that states a checkable fact (numbers, prices, dates, places, "
                "names of companies or people, product details, offers, customer results, events). "
                "Copy each phrase EXACTLY as it appears in the draft (3-10 words). "
                "Give the id of the FACT that supports it, or null if none does.\n"
                'Return {"spans": [{"quote": "...", "fact_id": "..." or null}]}\n\n'
                f"FACTS:\n{listing}\n\nDRAFT:\n{text}"}], role="spans", temperature=0)
        spans, taken = [], []
        for sp in (out.get("spans", []) if isinstance(out, dict) else []):
            loc = _locate(text, sp.get("quote", ""), taken)
            if loc:
                fid = sp.get("fact_id") if sp.get("fact_id") in by_id else None
                spans.append({"start": loc[0], "end": loc[1], "fact_id": fid})
                taken.append(loc)
    res = []
    for sp in sorted(spans, key=lambda x: x["start"]):
        f = by_id.get(sp["fact_id"])
        res.append({**sp, "quote": text[sp["start"]:sp["end"]], "verified": bool(f),
                    "fact": f.text if f else None, "source": f"{f.source} · {f.date}" if f else None})
    return res
