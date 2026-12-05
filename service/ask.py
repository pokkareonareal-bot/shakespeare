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

from core import config, learning as learn, llm, memory, registry, runtime
from core.events import emit, new_run
from factory.pipeline import hire
from qa import arena, claims, rules, slop, suite, writingbench

from . import workspace
from .spans import fact_spans

LEADS_FILE = config.DATA_DIR / "crm" / "leads.json"


def leads() -> list[dict]:
    return json.loads(LEADS_FILE.read_text(encoding="utf-8"))["leads"] if LEADS_FILE.exists() else []


def compose_request(intent: str, lead: dict | None) -> str:
    if not lead:
        return intent
    if lead.get("kind") == "post":
        return f"Instagram caption: {lead['name']}" + (f" ({lead['title']})" if lead.get("title") else "") + f". Goal: {intent}"
    if lead.get("kind") == "email":
        if lead.get("facts_tag"):
            return f"Cold sales email to {lead['name']}, {lead['title']}. Goal: {intent}"
        return f"Email: {lead['name']}" + (f" ({lead['title']})" if lead.get("title") else "") + f". Goal: {intent}"
    return f"{lead['name']}: {intent}"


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


MAX_ROUNDS = 6
FIRST_ROUND_DRAFTS = 3


def text_factory(name: str, module: dict, request: str, run_id: str, extra_facts, max_rounds: int = MAX_ROUNDS):
    """Drafts compete against each other, like a tournament with CI tests.

    Round 1: 3 drafts. Each runs the 5 fast tests; the champion is the one that
    beats the others head-to-head (fewer failing tests, ties go to a pairwise
    judge on this request's WritingBench criteria).
    Rounds 2..6: two challengers try to beat the champion: a rewrite of the
    champion using its failing tests as notes, and a fresh draft that avoids them.
    When the champion passes the fast five, it takes the WritingBench test.
    Stops when the champion passes all 6 tests; otherwise returns the champion
    after 6 rounds, with its failing tests."""
    spec = module["spec"]
    first = runtime.run_module(name, request, n=FIRST_ROUND_DRAFTS, run_id=run_id, extra_facts=extra_facts)
    messages, facts = first["messages"], first["facts"]
    crit = writingbench.criteria_for(request)
    emit(run_id, "criteria", "done", "WritingBench criteria for this request", data={"criteria": crit})
    drafts = first["drafts"]
    if config.MOCK:  # mock: start from weaker drafts so the rounds are visible
        from core.mock import DRAFTS, _kind
        k = _kind(messages[0]["content"])
        drafts = DRAFTS[k]["rough"] + DRAFTS[k]["baseline"][:1] + DRAFTS[k]["rough"]

    champion, rounds, n = None, [], 0
    for r in range(1, max_rounds + 1):
        if r > 1:
            fix = suite.notes(champion)
            drafts = [_rewrite(messages, champion["text"], fix, fresh=False),
                      _rewrite(messages, champion["text"], fix, fresh=True)]
        with ThreadPoolExecutor(max_workers=3) as ex:
            results = list(ex.map(lambda t: suite.run(t, facts, spec, request, crit, with_wb=False), drafts))
        matches = []
        for res in results:
            n += 1
            res = {**res, "id": n, "round": r}
            if champion is None:
                champion = res
                continue
            m = arena.match(champion, res, request, crit)
            matches.append({"champion": champion["id"], "challenger": n, **m})
            if m["winner"] == "challenger":
                champion = res
        cheap_ok = all(t["passed"] for t in champion["tests"] if t["name"] != "WritingBench")
        if cheap_ok and not champion.get("writingbench"):
            champion = suite.add_writingbench(champion, request, crit, spec)
        failing = [t["name"] for t in champion["tests"] if not t["passed"] and not t.get("skipped")]
        ids = range(n - len(results) + 1, n + 1)
        rounds.append({"round": r, "drafts": [{"id": i, "slop": x["slop"], "failed": x["failed"]} for i, x in zip(ids, results)],
                       "matches": matches, "champion": champion["id"], "passed": champion["passed"]})
        title = (f"Round {r}/{max_rounds}: draft {champion['id']} is champion" +
                 (" and passed all tests" if champion["passed"] else
                  f", failing {', '.join(failing) or 'WritingBench'}"))
        emit(run_id, "round", "done" if champion["passed"] else "fail", title,
             data={"round": r, "max": max_rounds, "drafts": len(results), "matches": matches,
                   "champion": champion["id"], "passed": champion["passed"], "tests": champion["tests"],
                   "slop": champion["slop"], "failing": failing})
        if champion["passed"]:
            break
    champion["n"] = len(rounds)
    return champion, rounds, facts, crit, messages


def ask(request: str, run_id: str | None = None, compare: bool = False, lead_id: str | None = None,
        wb: bool = True) -> dict:
    intent = request
    project, lead = workspace.find_item(lead_id)
    if lead is None:
        lead = next((l for l in leads() if l["id"] == lead_id), None)
    request = compose_request(request, lead)
    run_id = run_id or new_run("compare" if compare else "ask", request)
    emit(run_id, "run", "start", request, data={"mock": config.MOCK})
    try:
        tag = (lead or {}).get("facts_tag") or lead_id
        lead_facts = [f for f in memory.load_facts() if tag and tag in f.tags]
        if lead:
            emit(run_id, "lead", "done", f"Read {lead['name']}'s CRM record" if lead_facts else f"Opened {lead['name']}",
                 data={"lead": lead, "facts": [f.__dict__ for f in lead_facts]})
        reg = registry.load()
        name = route(request, reg)
        if name:
            emit(run_id, "router", "done", f"Agent found: {reg[name].get('title')}", data={"agent": name, "new": False})
        else:
            emit(run_id, "router", "done", "No agent for this yet. Deploying one.", data={"agent": None, "new": True})
            res = hire(request, run_id, nested=True)
            if not res.get("module"):
                emit(run_id, "run", "fail", "The factory could not build an agent", data=res.get("report") or {})
                return {"run_id": run_id, "ok": False}
            name = res["module"]["name"]
            reg = registry.load()

        entry, module = reg[name], registry.load_module(name)
        spec = module["spec"]
        best, rounds, facts, crit, messages = text_factory(name, module, request, run_id, lead_facts)

        texts = [best["text"]]
        with ThreadPoolExecutor(max_workers=2) as ex:
            all_spans = list(ex.map(lambda t: fact_spans(t, facts), texts))
        labels = ["Final" if best["passed"] else "Best draft"]
        options = [{"text": t, **split_subject(t), "spans": sp, "label": lb}
                   for t, sp, lb in zip(texts, all_spans, labels)]
        result = {"run_id": run_id, "ok": True, "agent": name, "title": entry.get("title"),
                  "version": entry.get("version"), "signal": learning_signal(spec), "brief": request,
                  "lead": lead, "text": best["text"], "slop": best["slop"], "hits": best["hits"],
                  "unsupported": best["unsupported"], "violations": best["violations"],
                  "tests": best["tests"], "passed": best["passed"], "rounds": rounds, "round": best["n"],
                  "champion": best["id"], "drafts_total": sum(len(r["drafts"]) for r in rounds),
                  "options": options, "facts": [f.__dict__ for f in facts]}
        if compare:
            base = suite.run(runtime.run_baseline(spec, request, facts), facts, spec, request, crit, with_wb=False)
            result["baseline"] = base
            emit(run_id, "compare", "done", f"plain model slop {base['slop']} vs ours {best['slop']}",
                 data={"ours": best, "baseline": base, "brief": request})
        rec = workspace.add_history({
            "project": (project or {}).get("id"), "item": lead_id, "item_name": (lead or {}).get("name", request[:40]),
            "kind": (lead or {}).get("kind", "doc"), "intent": intent, "request": request, "run_id": run_id,
            "agent": name, "agent_title": entry.get("title"), "version": entry.get("version"),
            "text": best["text"], "option": options[0], "tests": best["tests"], "passed": best["passed"],
            "slop": best["slop"], "rounds": len(rounds), "drafts_total": result["drafts_total"], "prompt": messages})
        result["history_id"] = rec["id"]
        emit(run_id, "result", "done", "Result ready", data=result)
        if wb:
            wbres = {"ours": best["writingbench"] or writingbench.evaluate(request, best["text"], crit)}
            if compare:
                wbres["baseline"] = writingbench.evaluate(request, result["baseline"]["text"], crit)
            result["writingbench"] = wbres
            workspace.update_history(rec["id"], wb=wbres["ours"]["score"], wb_criteria=wbres["ours"]["criteria"])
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
    pairs = len(learn.engagement_pairs(learn.engagement_rows(module)))
    return {"saved": True, "per_1k": round(rate, 1), "queued": queued, "pairs": pairs}


def learning(module: str) -> dict:
    reg = registry.load()
    spec = registry.load_module(module)["spec"] if module in reg else {}
    signal = learning_signal(spec)
    hist_path = config.TRAINING_DIR / "adapters.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8")).get(signal, {}) if hist_path.exists() else {}
    fname = "engagement.jsonl" if signal == "engagement" else "edits.jsonl"
    return {"signal": signal, "queued": _count(fname, module), "history": hist, **learn.summary(module, signal)}


if __name__ == "__main__":
    import sys
    print(json.dumps({k: v for k, v in ask(" ".join(sys.argv[1:]) or "Instagram caption for the Low Tide launch").items()
                      if k in ("agent", "signal", "text", "slop")}, indent=2, ensure_ascii=False))
