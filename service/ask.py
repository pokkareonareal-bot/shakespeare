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
import re
import time
from concurrent.futures import ThreadPoolExecutor

from core import config, llm, memory, registry, runtime
from core.events import emit, new_run
from factory.pipeline import hire
from qa import claims, rules, slop, suite, writingbench

from .spans import fact_spans

LEADS_FILE = config.DATA_DIR / "crm" / "leads.json"


def leads() -> list[dict]:
    return json.loads(LEADS_FILE.read_text(encoding="utf-8"))["leads"] if LEADS_FILE.exists() else []


def compose_request(intent: str, lead: dict | None) -> str:
    if not lead:
        return intent
    if lead.get("kind") == "post":
        return f"Instagram caption: {lead['name']}. Goal: {intent}"
    return f"Cold sales email to {lead['name']}, {lead['title']}. Goal: {intent}"


def split_subject(text: str) -> dict:
    m = re.match(r"\s*subject:\s*(.+?)\s*\n", text, re.I)
    if not m:
        return {"subject": "", "subject_offset": 0, "body": text.strip(), "body_offset": text.find(text.strip())}
    body_start = m.end()
    while body_start < len(text) and text[body_start] in "\n\r ":
        body_start += 1
    return {"subject": m.group(1), "subject_offset": m.start(1), "body": text[body_start:], "body_offset": body_start}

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


def _reason(d: dict) -> str:
    if d["unsupported"]:
        return "Unsourced claim"
    if d["violations"]:
        return "Brand rule: " + d["violations"][0]
    return "Slop: " + ", ".join(sorted({h["text"] for h in d["hits"]})[:3])


MAX_ATTEMPTS = 6


def _rewrite(messages: list[dict], prev: str, notes: list[str], fresh: bool) -> str:
    """Next attempt: revise the best draft with the failing tests as notes,
    or (every third attempt) start fresh with the notes, to escape a dead end."""
    if config.MOCK:
        from core.mock import DRAFTS, _kind
        return DRAFTS[_kind(messages[0]["content"])]["clean"][0]
    fix = "\n".join(f"- {n}" for n in notes)
    if fresh:
        msgs = messages[:-1] + [{"role": "user", "content": messages[-1]["content"] +
                                 f"\n\nEarlier drafts failed these tests. Avoid all of this:\n{fix}"}]
        return llm.chat(msgs, role="write", writer=True, temperature=0.95)
    return llm.chat(messages + [
        {"role": "assistant", "content": prev},
        {"role": "user", "content": f"This draft failed these tests:\n{fix}\n\nRewrite it so it passes all of them. "
                                    "Keep every fact and what already works. Output only the text."}],
        role="write", writer=True, temperature=0.6)


def text_factory(name: str, module: dict, request: str, run_id: str, extra_facts, max_attempts: int = MAX_ATTEMPTS):
    """Generate -> test -> iterate, like CI for text. Stops at the first attempt
    that passes all tests; otherwise returns the best of max_attempts."""
    spec = module["spec"]
    first = runtime.run_module(name, request, n=1, run_id=run_id, extra_facts=extra_facts)
    messages, facts = first["messages"], first["facts"]
    crit = writingbench.criteria_for(request)
    emit(run_id, "criteria", "done", "WritingBench criteria for this request", data={"criteria": crit})
    text, attempts, best = first["drafts"][0], [], None
    if config.MOCK:  # mock: start from a sloppy draft so the loop is visible
        from core.mock import DRAFTS, _kind
        text = DRAFTS[_kind(messages[0]["content"])]["rough"][0]
    for k in range(1, max_attempts + 1):
        if k > 1:
            text = _rewrite(messages, best["text"], suite.notes(attempts[-1]), fresh=(k % 3 == 1))
        res = {**suite.run(text, facts, spec, request, crit), "n": k}
        attempts.append(res)
        if best is None or suite.rank(res) < suite.rank(best):
            best = res
        failing = [t["name"] for t in res["tests"] if not t["passed"]]
        emit(run_id, "attempt", "done" if res["passed"] else "fail",
             f"Attempt {k}/{max_attempts}: " + ("all tests passed" if res["passed"] else "failed " + ", ".join(failing)),
             data={"n": k, "max": max_attempts, "passed": res["passed"], "tests": res["tests"],
                   "slop": res["slop"], "text": res["text"], "hits": res["hits"]})
        if res["passed"]:
            break
    return best, attempts, facts, crit


def ask(request: str, run_id: str | None = None, compare: bool = False, lead_id: str | None = None,
        wb: bool = True) -> dict:
    lead = next((l for l in leads() if l["id"] == lead_id), None)
    request = compose_request(request, lead)
    run_id = run_id or new_run("compare" if compare else "ask", request)
    emit(run_id, "run", "start", request, data={"mock": config.MOCK})
    try:
        lead_facts = [f for f in memory.load_facts() if lead_id and lead_id in f.tags]
        if lead:
            emit(run_id, "lead", "done", f"Read {lead['name']}'s CRM record", data={"lead": lead, "facts": [f.__dict__ for f in lead_facts]})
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
        best, attempts, facts, crit = text_factory(name, module, request, run_id, lead_facts)

        first = attempts[0]
        texts = [best["text"]] + ([first["text"]] if first["text"] != best["text"] else [])
        with ThreadPoolExecutor(max_workers=2) as ex:
            all_spans = list(ex.map(lambda t: fact_spans(t, facts), texts))
        labels = ["Final" if best["passed"] else "Best attempt", "First attempt"]
        options = [{"text": t, **split_subject(t), "spans": sp, "label": lb}
                   for t, sp, lb in zip(texts, all_spans, labels)]
        result = {"run_id": run_id, "ok": True, "agent": name, "title": entry.get("title"),
                  "version": entry.get("version"), "signal": learning_signal(spec), "brief": request,
                  "lead": lead, "text": best["text"], "slop": best["slop"], "hits": best["hits"],
                  "unsupported": best["unsupported"], "violations": best["violations"],
                  "tests": best["tests"], "passed": best["passed"], "attempt": best["n"],
                  "attempts": [{k: a[k] for k in ("n", "passed", "failed", "slop", "tests", "text")} for a in attempts],
                  "options": options, "facts": [f.__dict__ for f in facts]}
        if compare:
            base = suite.run(runtime.run_baseline(spec, request, facts), facts, spec, request, crit, with_wb=False)
            result["baseline"] = base
            emit(run_id, "compare", "done", f"plain model slop {base['slop']} vs ours {best['slop']}",
                 data={"ours": best, "baseline": base, "brief": request})
        emit(run_id, "result", "done", "Result ready", data=result)
        if wb:
            wbres = {"ours": best["writingbench"] or writingbench.evaluate(request, best["text"], crit)}
            if compare:
                wbres["baseline"] = writingbench.evaluate(request, result["baseline"]["text"], crit)
            result["writingbench"] = wbres
            emit(run_id, "writingbench", "done",
                 " · ".join(f"{k} {v['score']}/10" for k, v in wbres.items()), data=wbres)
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
