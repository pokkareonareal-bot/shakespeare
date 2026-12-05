"""Slop score, ported from EQ-Bench's slop-score (Sam Paech, MIT):
https://github.com/sam-paech/slop-score

  score = 100 * (0.60 * norm(slop words per 1k words)
               + 0.25 * norm("not X, but Y" patterns per 1k chars)
               + 0.15 * norm(slop trigrams per 1k words))

norm() maps each rate onto the range seen across models on the slop-score
leaderboard (data/leaderboard_results.json, Nov 2025), clamped to 0..1.
0 = no detectable slop, 100 = as sloppy as the worst models on the leaderboard.

Word and trigram lists: qa/data/slop_list*.json (EQ-Bench, MIT; tuned on fiction).
We add qa/data/marketing_slop.json (ours) because EQ-Bench's lists target
fiction and miss marketing cliches. `score` uses both; `score_eqbench_lists`
uses EQ-Bench's lists only, for transparency. The contrast regexes are
simplified Python adaptations of slop-score's stage-1 patterns.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"

# Normalization ranges from slop-score leaderboard_results.json (min/max +-10%)
RANGES = {"words": (2.1215, 43.9248), "trigrams": (-0.0271, 1.2294), "contrast": (-0.0323, 0.8882)}

STOP = set("a an the and or but of to in on at for with by from as is are was were be been it its "
           "this that these those i you he she we they me him her us them my your his our their "
           "so than then there here very just".split())

CONTRAST = [
    # not X, but Y
    re.compile(r"\b(?:isn't|aren't|wasn't|weren't|is not|are not|was not|were not|not)(?!\s+(?:that|only)\b)\s+[^.?!]{1,100}?[,;:]\s*but\s+(?!when|while|which|who|if|that|because|although|though|we|i|you)", re.I),
    # it's not X, it's Y   /   not just X. It's Y
    re.compile(r"\b(?:it|this|that)(?:'s| is)\s+not\s+(?:just\s+)?[^.?!]{1,80}?[,;.\-—]\s*(?:it|this|that)(?:'s| is)\b", re.I),
    # not X - it's Y (dash form)
    re.compile(r"\b(?:\w+n't|not)\s+(?:just|only|merely)?\s*[^.?!]{1,120}?\s(?:-|—|–)\s*(?:it|they|this|that)(?:'s|'re| is| are)\b", re.I),
    # more than just X
    re.compile(r"\bmore than just\b", re.I),
]


def _load_list(name: str) -> set[str]:
    p = DATA / name
    if not p.exists():
        return set()
    data = json.loads(p.read_text(encoding="utf-8"))
    out = set()
    for item in data:
        s = item[0] if isinstance(item, list) else item
        out.add(str(s).lower().strip())
    return out


@lru_cache(maxsize=1)
def lists():
    eq_words = _load_list("slop_list.json")
    eq_tri = _load_list("slop_list_trigrams.json")
    mk = json.loads((DATA / "marketing_slop.json").read_text(encoding="utf-8"))
    mk_words = {w.lower() for w in mk["words"]}
    mk_phrases = [p.lower() for p in mk["phrases"]]
    return eq_words, eq_tri, mk_words, mk_phrases


def _norm(v: float, key: str) -> float:
    lo, hi = RANGES[key]
    return max(0.0, min(1.0, (v - lo) / (hi - lo)))


def _normalize_text(t: str) -> str:
    for a, b in {"“": '"', "”": '"', "‘": "'", "’": "'"}.items():
        t = t.replace(a, b)
    return t


def score(text: str) -> dict:
    """Returns score (0-100), components, and hits with character spans for highlighting."""
    text = _normalize_text(text or "")
    eq_words, eq_tri, mk_words, mk_phrases = lists()
    toks = [(m.group(0).lower(), m.start(), m.end())
            for m in re.finditer(r"[A-Za-z]+(?:'[A-Za-z]+)?(?:-[A-Za-z]+)*", text)]
    n = max(len(toks), 1)
    hits = []

    word_hits_eq = word_hits_all = 0
    for w, s, e in toks:
        if w in eq_words:
            word_hits_eq += 1
            word_hits_all += 1
            hits.append({"start": s, "end": e, "text": text[s:e], "kind": "word", "list": "eqbench"})
        elif w in mk_words:
            word_hits_all += 1
            hits.append({"start": s, "end": e, "text": text[s:e], "kind": "word", "list": "marketing"})

    low = text.lower()
    for p in mk_phrases:
        for m in re.finditer(r"\b" + re.escape(p) + r"\b", low):
            word_hits_all += 1
            hits.append({"start": m.start(), "end": m.end(), "text": text[m.start():m.end()],
                         "kind": "phrase", "list": "marketing"})

    content = [(w, s, e) for w, s, e in toks if w not in STOP]
    tri_hits = 0
    for i in range(len(content) - 2):
        tg = " ".join(c[0] for c in content[i:i + 3])
        if tg in eq_tri:
            tri_hits += 1
            hits.append({"start": content[i][1], "end": content[i + 2][2],
                         "text": text[content[i][1]:content[i + 2][2]], "kind": "trigram", "list": "eqbench"})

    contrast_hits = 0
    for rx in CONTRAST:
        for m in rx.finditer(text):
            contrast_hits += 1
            hits.append({"start": m.start(), "end": m.end(), "text": text[m.start():m.end()],
                         "kind": "not-x-but-y", "list": "eqbench-pattern"})

    chars = max(len(text), 1)
    words_rate_all = word_hits_all / n * 1000
    words_rate_eq = word_hits_eq / n * 1000
    tri_rate = tri_hits / n * 1000
    contrast_rate = contrast_hits / chars * 1000

    def combine(wr):
        return round((0.60 * _norm(wr, "words") + 0.25 * _norm(contrast_rate, "contrast")
                      + 0.15 * _norm(tri_rate, "trigrams")) * 100, 1)

    hits.sort(key=lambda h: h["start"])
    return {
        "score": combine(words_rate_all),
        "score_eqbench_lists": combine(words_rate_eq),
        "words": len(toks),
        "slop_words_per_1k": round(words_rate_all, 1),
        "contrast_per_1k_chars": round(contrast_rate, 2),
        "trigrams_per_1k": round(tri_rate, 2),
        "hits": hits,
    }


if __name__ == "__main__":
    import sys
    t = " ".join(sys.argv[1:]) or "Elevate your mornings. It's not just coffee, it's an experience."
    r = score(t)
    print(r["score"], [h["text"] for h in r["hits"]])
