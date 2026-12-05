"""Brand rule checks from the module spec. Deterministic and auditable."""
from __future__ import annotations

import re

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")

SIGNOFF = re.compile(r"^\s*(best|best regards|best wishes|all the best|cheers|thanks|regards)[,!.]?\s*$", re.I | re.M)


def check(text: str, spec: dict) -> list[str]:
    r = spec.get("brand_rules", {})
    out = []
    low = SIGNOFF.sub("", text).lower()  # "Best," as a sign-off is not a "best coffee" claim
    for w in r.get("banned_words", []):
        if re.search(r"\b" + re.escape(w.lower()) + r"\b", low):
            out.append(f"uses banned word '{w}'")
    words = len(re.findall(r"\S+", text))
    if r.get("max_words") and words > r["max_words"]:
        out.append(f"{words} words, limit is {r['max_words']}")
    if not r.get("allow_exclamation", False) and "!" in text:
        out.append("has an exclamation mark")
    if not r.get("allow_emoji", False) and EMOJI.search(text):
        out.append("has emoji")
    return out
