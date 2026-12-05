"""Runs a deployed agent (module): pull facts from memory, fill the module's
prompt template, call the writer model, return drafts plus the exact prompt."""
from __future__ import annotations

from . import config, learning, llm, memory, registry
from .events import emit


class SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def format_rules(spec: dict) -> str:
    r = spec.get("brand_rules", {})
    lines = []
    if r.get("max_words"):
        lines.append(f"- At most {r['max_words']} words.")
    if r.get("banned_words"):
        lines.append(f"- Never use these words: {', '.join(r['banned_words'])}.")
    if not r.get("allow_exclamation", False):
        lines.append("- No exclamation marks.")
    if not r.get("allow_emoji", False):
        lines.append("- No emoji.")
    for m in r.get("must_include", []):
        lines.append(f"- Must include: {m}.")
    for extra in r.get("other", []):
        lines.append(f"- {extra}")
    lines.append("- Use only the facts listed. Never invent numbers, dates, prices, results or claims.")
    return "\n".join(lines)


SOCIAL = {"instagram", "x", "twitter", "linkedin", "tiktok", "facebook", "threads", "social"}


def signal_for(spec: dict) -> str:
    return "engagement" if (spec.get("channel") or "").lower() in SOCIAL else "edits"


def build_messages(spec: dict, template: str, brief: str, facts: list[memory.Fact],
                   notes: str = "", exemplars: list[dict] | None = None) -> list[dict]:
    system = (f"You are the {spec.get('title', spec['name'])} writer for {config.BRAND_NAME}. "
              "Write like a person who works there. Output only the finished text.")
    user = template.format_map(SafeDict(
        brief=brief,
        facts="\n".join(f.line() for f in facts) or "- (no facts found)",
        rules=format_rules(spec),
        format=spec.get("output_format", ""),
        brand=config.BRAND_NAME,
    ))
    if exemplars:
        user += ("\n\nWhat has worked before for this company. Match the voice and structure. "
                 "Do not copy sentences, and use only facts from the list above:\n" +
                 "\n".join(f"Example {i + 1} ({e['why']}):\n{e['text']}" for i, e in enumerate(exemplars)))
    if notes:
        user += f"\n\nAudition notes from the last attempt (fix these):\n{notes}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def run_module(name: str, brief: str, n: int | None = None, run_id: str | None = None,
               module: dict | None = None, extra_facts: list | None = None) -> dict:
    """module can be passed directly (used by the audition before deploy).
    extra_facts: facts that must be included (e.g. the lead's CRM record)."""
    m = module or registry.load_module(name)
    spec, template, cfg = m["spec"], m["template"], m["config"]
    facts, used = memory.search(brief + " " + spec.get("task", ""), tags=spec.get("fact_tags"))
    if extra_facts:
        ids = {f.id for f in extra_facts}
        facts = list(extra_facts) + [f for f in facts if f.id not in ids]
    emit(run_id, "memory", "done", f"{len(facts)} facts from {used}",
         data={"backend": used, "facts": [f.__dict__ for f in facts]})
    ex = []
    if module is None:  # deployed agents only; not while the factory is still testing a build
        try:
            ex = learning.exemplars(name, signal_for(spec))
        except Exception:
            ex = []
    if ex:
        emit(run_id, "learning", "done", f"{len(ex)} learned example(s) added to the prompt",
             data={"count": len(ex), "signal": signal_for(spec), "why": [e["why"] for e in ex]})
    messages = build_messages(spec, template, brief, facts, exemplars=ex)
    emit(run_id, "musician", "prompt", f"Prompt for agent '{name}'",
         data={"module": name, "messages": messages, "fact_ids": [f.id for f in facts]})
    drafts = []
    for _ in range(n or cfg.get("n_variants", 1)):
        drafts.append(llm.chat(messages, role="write", writer=True,
                               temperature=cfg.get("temperature", 0.9)))
    return {"module": name, "brief": brief, "messages": messages, "facts": facts, "drafts": drafts}


def run_baseline(spec: dict, brief: str, facts: list[memory.Fact]) -> str:
    """Plain model, same brief and same facts, no module: the fair comparison."""
    messages = [{"role": "user", "content":
                 f"Write {spec.get('task', 'this')} for {config.BRAND_NAME}.\n\nBrief: {brief}\n\n"
                 "Facts about the company:\n" + "\n".join(f"- {f.text}" for f in facts)}]
    return llm.chat(messages, role="baseline", model=config.BASELINE_MODEL, temperature=0.7)
