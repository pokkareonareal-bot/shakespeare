"""The text test suite: every draft is tested like code in CI.

Cheap, deterministic tests run first; the expensive model-judged test
(WritingBench) only runs once the cheap ones pass.

  1. brand_rules   banned words, length, no "!", no emoji              (spec)
  2. facts         0 claims that company memory doesn't back           (claim check)
  3. slop          EQ-Bench slop-score formula <= max_slop             (EQ-Bench, MIT)
  4. ai_tells      openers, em dashes, "Here's", "Let's dive in"...     (our list)
  5. readability   Flesch reading ease >= min_readability              (Flesch, 1948)
  6. writingbench  mean of 5 request-specific criteria >= min_wb        (WritingBench, Apache-2.0)
"""
from __future__ import annotations

import re

from . import claims, rules, slop, writingbench

DEFAULTS = {"max_slop": 10, "min_readability": 50, "min_writingbench": 7.0, "max_em_dashes": 1}

AI_TELLS = [
    (r"\bI hope (this|you|all) ", "'I hope this...' opener"),
    (r"\bIn today's\b", "'In today's...' opener"),
    (r"\bHere's (the thing|why|how|what)\b", "'Here's the thing/why'"),
    (r"\blet's (dive|delve|explore|unpack)\b", "'Let's dive in'"),
    (r"\b(I|we) wanted to reach out\b", "'wanted to reach out'"),
    (r"\bAs an AI\b", "'As an AI'"),
    (r"\b(Whether you're|whether it's)\b", "'Whether you're...'"),
    (r"\bin conclusion\b", "'In conclusion'"),
    (r"\b(game[- ]changer|next level|look no further)\b", "hype phrase"),
    (r"\b(\w+), (\w+),? and (\w+) (experience|solution|journey)\b", "rule-of-three hype"),
]


def _syllables(word: str) -> int:
    w = word.lower().strip("'")
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups)
    if w.endswith("e") and not w.endswith(("le", "ee")) and n > 1:
        n -= 1
    return max(1, n)


def flesch(text: str) -> float:
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text)
    sentences = max(1, len(re.findall(r"[.!?]+(\s|$)", text)) or 1)
    if not words:
        return 100.0
    syl = sum(_syllables(w) for w in words)
    return round(206.835 - 1.015 * (len(words) / sentences) - 84.6 * (syl / len(words)), 1)


def ai_tells(text: str, max_dashes: int) -> list[str]:
    found = [label for rx, label in AI_TELLS if re.search(rx, text, re.I)]
    dashes = text.count("—") + text.count("–")
    if dashes > max_dashes:
        found.append(f"{dashes} em dashes")
    return found


def run(text: str, facts, spec: dict, query: str, criteria: list[dict] | None = None,
        with_wb: bool = True) -> dict:
    bar = {**DEFAULTS, **{k: v for k, v in spec.get("quality_bar", {}).items() if k in DEFAULTS}}
    s = slop.score(text)
    viol = rules.check(text, spec)
    unsup = claims.check(text, facts)["unsupported"]
    tells = ai_tells(text, bar["max_em_dashes"])
    read = flesch(text)
    tests = [
        {"name": "Brand rules", "passed": not viol, "value": len(viol), "detail": "; ".join(viol) or "ok"},
        {"name": "Facts", "passed": not unsup, "value": len(unsup),
         "detail": "; ".join(u["claim"] for u in unsup) or "every claim backed by memory"},
        {"name": "Slop", "passed": s["score"] <= bar["max_slop"], "value": s["score"],
         "detail": f"{s['score']} (max {bar['max_slop']})" + (": " + ", ".join(sorted({h['text'] for h in s['hits']})[:5]) if s["hits"] else "")},
        {"name": "AI tells", "passed": not tells, "value": len(tells), "detail": "; ".join(tells) or "none"},
        {"name": "Readability", "passed": read >= bar["min_readability"], "value": read,
         "detail": f"Flesch {read} (min {bar['min_readability']})"},
    ]
    cheap_ok = all(t["passed"] for t in tests)
    wb = None
    if with_wb and cheap_ok:
        wb = writingbench.evaluate(query, text, criteria)
        tests.append({"name": "WritingBench", "passed": wb["score"] >= bar["min_writingbench"], "value": wb["score"],
                      "detail": f"{wb['score']}/10 (min {bar['min_writingbench']})"})
    else:
        tests.append({"name": "WritingBench", "passed": False, "value": None, "skipped": True,
                      "detail": "runs after the other 5 pass"})
    failed = [t for t in tests if not t["passed"]]
    return {"text": text, "tests": tests, "passed": not failed, "failed": len(failed),
            "slop": s["score"], "hits": s["hits"], "unsupported": unsup, "violations": viol,
            "readability": read, "writingbench": wb}


def add_writingbench(result: dict, query: str, criteria: list[dict] | None, spec: dict) -> dict:
    """Run the expensive test on a draft that already passed the cheap five."""
    bar = {**DEFAULTS, **{k: v for k, v in spec.get("quality_bar", {}).items() if k in DEFAULTS}}
    wb = writingbench.evaluate(query, result["text"], criteria)
    tests = [t for t in result["tests"] if t["name"] != "WritingBench"]
    tests.append({"name": "WritingBench", "passed": wb["score"] >= bar["min_writingbench"], "value": wb["score"],
                  "detail": f"{wb['score']}/10 (min {bar['min_writingbench']})"})
    failed = [t for t in tests if not t["passed"]]
    return {**result, "tests": tests, "writingbench": wb, "passed": not failed, "failed": len(failed)}


def notes(result: dict) -> list[str]:
    """Failures turned into instructions for the next attempt."""
    out = []
    for t in result["tests"]:
        if t["passed"] or t.get("skipped"):
            continue
        if t["name"] == "Slop":
            words = sorted({h["text"] for h in result["hits"]})
            out.append("Remove these overused phrases: " + ", ".join(words[:10]) + "." if words else "Use plainer, more specific wording.")
        elif t["name"] == "Facts":
            out.append(f"Remove claims no company fact supports: {t['detail']}.")
        elif t["name"] == "Brand rules":
            out.append(f"Fix brand rules: {t['detail']}.")
        elif t["name"] == "AI tells":
            out.append(f"Remove these AI-sounding patterns: {t['detail']}.")
        elif t["name"] == "Readability":
            out.append("Use shorter sentences and simpler words.")
        elif t["name"] == "WritingBench":
            weak = [c for c in (result["writingbench"] or {}).get("criteria", []) if c["score"] < 7]
            for c in weak[:3]:
                out.append(f"Improve '{c['name']}': {c.get('reason', '')[:200]}")
    return out


def rank(result: dict) -> tuple:
    wb = (result["writingbench"] or {}).get("score", 0)
    return (result["failed"], result["slop"], -wb)
