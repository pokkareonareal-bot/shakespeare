"""What the UI calls.

ask(request):
  1. route    pick the deployed agent for this kind of writing
  2. deploy   if none fits, the software factory builds one
              (spec -> build -> test vs plain model -> deploy)
  3. write    the agent writes drafts with facts from company memory
  4. clean    one cleanup pass: slop, unsupported claims, broken rules
  5. result   text + scores + the learning signal this agent uses

Learning signals (how each agent keeps improving):
  engagement  social posts: impressions and saves/likes -> preference pairs -> LoRA (DPO)
  edits       emails and documents: the writer's edited version beats the draft -> pairs -> LoRA (DPO)
"""
from __future__ import annotations

import difflib
import hashlib
import json
import time

from core import config, llm, registry, runtime
from core.events import emit, new_run
from factory.pipeline import hire
from qa import claims, rules, slop

SOCIAL = {"instagram", "x", "twitter", "linkedin", "tiktok", "facebook", "threads", "social"}
FEEDBACK_DIR = config.TRAINING_DIR / "feedback"


def learning_signal(spec: dict) -> str:
    return "engagement" if (spec.get("channel") or "").lower() in SOCIAL else "edits"


def route(request: str, reg: dict) -> str | None:
    if not reg:
        return None
    if config.MOCK:
        t = request.lower()
        for name, m in reg.items():
            ch = (m.get("channel") or "").lower()
            if any(k in t for k in ("caption", "instagram", "post")) and ch in SOCIAL:
                return name
            if any(k in t for k in ("email", "outreach")) and ch == "email":
                return name
        return None
    menu = "\n".join(f"- {n}: {m.get('title')} ({m.get('task')}, channel {m.get('channel')})" for n, m in reg.items())
    out = llm.chat_json([
        {"role": "system", "content": "You route writing requests to the right agent. Reply in JSON."},
        {"role": "user", "content":
            f"Request: {request}\n\nAgents:\n{menu}\n\n"
            "Which agent writes this kind of text? If none is made for this kind of writing, answer null. "
            'Return {"agent": "<name>" or null}'}], role="router", temperature=0)
    name = out.get("agent") if isinstance(out, dict) else None
    return name if name in reg else None


def judge(text: str, facts, spec: dict) -> dict:
    s = slop.score(text)
    return {"text": text, "slop": s["score"], "hits": s["hits"],
            "unsupported": claims.check(text, facts)["unsupported"], "violations": rules.check(text, spec)}


def _needs_cleanup(d: dict) -> bool:
    return bool(d["hits"] or d["unsupported"] or d["violations"])


def cleanup_once(messages: list[dict], best: dict, spec: dict, facts) -> tuple[dict, list[str]]:
    problems = []
    words = sorted({h["text"] for h in best["hits"]})
    if words:
        problems.append("Rewrite without these cliches: " + ", ".join(words) + ".")
    for u in best["unsupported"]:
        problems.append(f"Remove this claim, no company fact supports it: {u['claim']}.")
    for v in best["violations"]:
        problems.append(f"Fix: {v}.")
    if config.MOCK:
        from core.mock import DRAFTS, _kind
        text = DRAFTS[_kind(messages[0]["content"])]["clean"][0]
    else:
        text = llm.chat(messages + [
            {"role": "assistant", "content": best["text"]},
            {"role": "user", "content": "Revise this once. " + " ".join(problems) +
             " Keep the facts and everything that works. Output only the revised text."}],
            role="cleanup", writer=True, temperature=0.4)
    return judge(text, facts, spec), problems


def ask(request: str, run_id: str | None = None, compare: bool = False) -> dict:
    run_id = run_id or new_run("compare" if compare else "ask", request)
    emit(run_id, "run", "start", request, data={"mock": config.MOCK})
    try:
        reg = registry.load()
        name = route(request, reg)
        if name:
            emit(run_id, "router", "done", f"Agent found: {reg[name].get('title')}", data={"agent": name, "new": False})
        else:
            emit(run_id, "router", "done", "No agent for this yet. Deploying one.", data={"agent": None, "new": True})
            res = hire(request, run_id, nested=True)
            if not res["passed"]:
                emit(run_id, "run", "fail", "The new agent did not pass its tests", data=res.get("report") or {})
                return {"run_id": run_id, "ok": False}
            name = res["module"]["name"]
            reg = registry.load()

        entry, module = reg[name], registry.load_module(name)
        spec = module["spec"]
        out = runtime.run_module(name, request, run_id=run_id)
        facts = out["facts"]
        drafts = sorted((judge(d, facts, spec) for d in out["drafts"]),
                        key=lambda d: (len(d["violations"]) + len(d["unsupported"]), d["slop"]))
        best = drafts[0]
        emit(run_id, "write", "done", f"{len(drafts)} drafts written, best slop {best['slop']}",
             data={"drafts": drafts})

        final, problems = best, []
        if _needs_cleanup(best):
            final, problems = cleanup_once(out["messages"], best, spec, facts)
        emit(run_id, "cleanup", "done",
             f"slop {best['slop']} -> {final['slop']}" if problems else "Nothing to clean",
             data={"before": best, "after": final, "problems": problems})

        result = {"run_id": run_id, "ok": True, "agent": name, "title": entry.get("title"),
                  "version": entry.get("version"), "signal": learning_signal(spec), "brief": request,
                  "text": final["text"], "slop": final["slop"], "hits": final["hits"],
                  "unsupported": final["unsupported"], "violations": final["violations"],
                  "facts": [f.__dict__ for f in facts]}
        if compare:
            base = judge(runtime.run_baseline(spec, request, facts), facts, spec)
            result["baseline"] = base
            emit(run_id, "compare", "done", f"plain model slop {base['slop']} vs ours {final['slop']}",
                 data={"ours": final, "baseline": base, "brief": request})
        emit(run_id, "result", "done", "Result ready", data=result)
        emit(run_id, "run", "end", "Done")
        return result
    except Exception as e:
        emit(run_id, "run", "fail", f"Error: {e}")
        raise


# ---------- learning signals ----------

def _append(fname: str, row: dict) -> int:
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    path = FEEDBACK_DIR / fname
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return _count(fname, row.get("module"))


def _count(fname: str, module: str | None = None) -> int:
    path = FEEDBACK_DIR / fname
    if not path.exists():
        return 0
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return sum(1 for r in rows if module is None or r.get("module") == module)


def log_edit(module: str, brief: str, original: str, edited: str) -> dict:
    a, b = original.split(), edited.split()
    if a == b:
        return {"saved": False, "reason": "no changes"}
    changed = 1 - difflib.SequenceMatcher(None, a, b).ratio()
    queued = _append("edits.jsonl", {"module": module, "brief": brief, "original": original,
                                     "edited": edited, "changed": round(changed, 3), "ts": time.time()})
    return {"saved": True, "changed_pct": round(changed * 100), "queued": queued}


def log_engagement(module: str, brief: str, text: str, impressions: int, engagements: int) -> dict:
    queued = _append("engagement.jsonl", {
        "module": module, "brief_id": hashlib.sha1(brief.encode()).hexdigest()[:8], "brief": brief,
        "variant": hashlib.sha1(text.encode()).hexdigest()[:6], "text": text,
        "sent": int(impressions), "positive": int(engagements),
        "randomized": False, "ts": time.time()})
    rate = engagements / impressions * 1000 if impressions else 0
    return {"saved": True, "per_1k": round(rate, 1), "queued": queued}


def learning(module: str) -> dict:
    reg = registry.load()
    spec = registry.load_module(module)["spec"] if module in reg else {}
    signal = learning_signal(spec)
    hist_path = config.TRAINING_DIR / "adapters.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8")).get(signal, {}) if hist_path.exists() else {}
    fname = "engagement.jsonl" if signal == "engagement" else "edits.jsonl"
    return {"signal": signal, "queued": _count(fname, module), "history": hist}


if __name__ == "__main__":
    import sys
    print(json.dumps({k: v for k, v in ask(" ".join(sys.argv[1:]) or "Instagram caption for the Low Tide launch").items()
                      if k in ("agent", "signal", "text", "slop")}, indent=2, ensure_ascii=False))
