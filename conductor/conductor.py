"""The conductor: takes a request, picks which musicians play, writes each one
its brief, and collects the drafts (scored for slop).

  python -m conductor.conductor "Launch week for our new cold brew"

Decision kept small on purpose: choose from the deployed modules only.
"""
from __future__ import annotations

import sys

from core import config, llm, registry, runtime
from core.events import emit, new_run
from qa import slop


def plan(request: str, reg: dict) -> list[dict]:
    if not reg:
        return []
    if config.MOCK:
        return [{"module": n, "brief": request} for n in reg]
    menu = "\n".join(f"- {n}: {m.get('title')} ({m.get('task')})" for n, m in reg.items())
    out = llm.chat_json([
        {"role": "system", "content": "You are the conductor of a team of writing agents. Reply in JSON."},
        {"role": "user", "content":
            f"Request: {request}\n\nMusicians available:\n{menu}\n\n"
            "Pick only the musicians this request needs and write each a one-sentence brief. "
            'Return {"plan": [{"module": "<name>", "brief": "..."}]}'}], role="conductor", temperature=0)
    return [p for p in out.get("plan", []) if p.get("module") in reg]


def perform(request: str, run_id: str | None = None) -> dict:
    run_id = run_id or new_run("perform", request)
    reg = registry.load()
    emit(run_id, "run", "start", f"Performing: {request}", data={"mock": config.MOCK})
    emit(run_id, "conductor", "start", "Conductor reading the request")
    steps = plan(request, reg)
    emit(run_id, "conductor", "done", f"Cueing {len(steps)} musician(s): " + ", ".join(s['module'] for s in steps),
         data={"plan": steps})
    results = []
    for s in steps:
        out = runtime.run_module(s["module"], s["brief"], run_id=run_id)
        drafts = []
        for d in out["drafts"]:
            sc = slop.score(d)
            drafts.append({"text": d, "slop": sc["score"], "hits": sc["hits"]})
        drafts.sort(key=lambda x: x["slop"])
        emit(run_id, "musician", "done", f"{s['module']}: {len(drafts)} drafts",
             data={"module": s["module"], "brief": s["brief"], "drafts": drafts})
        results.append({"module": s["module"], "drafts": drafts})
    emit(run_id, "run", "end", "Performance done")
    return {"run_id": run_id, "results": results}


if __name__ == "__main__":
    print(perform(" ".join(sys.argv[1:]) or "Launch week for our new cold brew")["run_id"])
