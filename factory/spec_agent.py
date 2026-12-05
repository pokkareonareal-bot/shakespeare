"""Spec agent (Stage 1: Specification & Requirements).
Turns a plain request ("we need a cold sales email writer") into a module spec."""
from __future__ import annotations

import re

from core import config, llm, memory
from core.events import emit

SCHEMA = """{
  "name": "kebab-case-id",
  "title": "Human title",
  "task": "what one output is, e.g. 'an Instagram caption'",
  "channel": "instagram | email | linkedin | x | web | other",
  "inputs": ["brief", "..."],
  "output_format": "exact shape and length of one output",
  "brand_rules": {"banned_words": [], "max_words": 0, "allow_exclamation": false,
                  "allow_emoji": false, "must_include": [], "other": []},
  "fact_tags": ["tags of company facts this module needs"],
  "metric": "the real-world outcome to learn from (e.g. reply rate)",
  "quality_bar": {"max_slop": 20, "max_unsupported_claims": 0},
  "test_briefs": ["5 realistic, varied briefs for the audition"],
  "n_variants": 3
}"""

DEFAULTS = {"inputs": ["brief"], "output_format": "", "fact_tags": [], "metric": "engagement",
            "quality_bar": {"max_slop": 20, "max_unsupported_claims": 0}, "n_variants": 3}


def _all_tags() -> list[str]:
    return sorted({t for f in memory.load_facts() for t in f.tags})


def write_spec(request: str, run_id: str | None = None) -> dict:
    emit(run_id, "spec", "start", "Writing the part (spec)", detail=request)
    rules = memory.rules_facts()
    spec = llm.chat_json([
        {"role": "system", "content": "You write precise specs for writing modules. Reply with JSON only."},
        {"role": "user", "content":
            f"Company: {config.BRAND_NAME}\nRequest: {request}\n\n"
            f"Brand rules from company memory:\n" + "\n".join(f.line() for f in rules) +
            f"\n\nAvailable fact tags: {', '.join(_all_tags())}\n\n"
            f"Write the spec as JSON with exactly these keys:\n{SCHEMA}\n"
            "Copy every banned word from the brand rules into brand_rules.banned_words. "
            "Pick fact_tags only from the available tags."}], role="spec", temperature=0.2)
    for k, v in DEFAULTS.items():
        spec.setdefault(k, v)
    spec.setdefault("brand_rules", {})
    spec["name"] = re.sub(r"[^a-z0-9-]+", "-", spec.get("name", "module").lower()).strip("-") or "module"
    spec.setdefault("title", spec["name"].replace("-", " ").title())
    spec.setdefault("task", request)
    spec["test_briefs"] = (spec.get("test_briefs") or [request])[:5]
    spec["request"] = request
    emit(run_id, "spec", "done", f"Spec: {spec['title']} · metric: {spec['metric']}", data={"spec": spec})
    return spec
