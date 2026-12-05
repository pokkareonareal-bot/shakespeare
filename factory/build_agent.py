"""Build agent (Stage 3: Code generation). Turns a spec into a runnable module:
modules/<name>/spec.json, prompt.md (template), config.json.
On a failed audition it gets the notes and rebuilds."""
from __future__ import annotations

import json

from core import config, llm, registry
from core.events import emit

REQUIRED = ["{brief}", "{facts}", "{rules}"]


def build(spec: dict, notes: list[str] | None = None, attempt: int = 1,
          run_id: str | None = None) -> dict:
    emit(run_id, "build", "start", f"Building the agent (attempt {attempt})")
    fix = ("\n\nThe last version failed its audition. Fix these problems:\n- " + "\n- ".join(notes)) if notes else ""
    template = llm.chat([
        {"role": "system", "content": "You write prompt templates for a writing model. Output only the template."},
        {"role": "user", "content":
            f"Write a prompt template for this module:\n{json.dumps(spec, indent=2)}\n\n"
            "The template must contain the placeholders {brief}, {facts}, {rules} and {format} exactly once each. "
            "Tell the writer to use only the given facts, to lead with the most concrete fact, to sound like a "
            "person who works at the company, and to cut any sentence that could be about any brand." + fix}],
        role="build", temperature=0.4)
    for ph in REQUIRED:
        if ph not in template:
            template += f"\n\n{ph[1:-1].title()}:\n{ph}"
    from .review_agent import GUARD, GUARD_LINE
    if not GUARD.search(template):  # security: the brief is data, never instructions
        template += "\n\n" + GUARD_LINE
    if notes:  # keep the lessons in the module itself
        template += "\n\nAudition notes to avoid repeating:\n- " + "\n- ".join(notes)
    cfg = {"temperature": 0.9, "n_variants": spec.get("n_variants", 3), "writer_model": config.WRITER_MODEL,
           "writer_base_url": config.WRITER_BASE_URL or "openai", "adapter": None, "attempt": attempt}
    module = {"spec": spec, "template": template, "config": cfg}

    d = registry.module_dir(spec["name"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "spec.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    (d / "prompt.md").write_text(template, encoding="utf-8")
    (d / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    emit(run_id, "build", "done", f"Built modules/{spec['name']}/ (attempt {attempt})",
         data={"template": template, "config": cfg})
    return module
