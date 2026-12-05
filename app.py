"""Web server. Run:  python app.py   then open http://localhost:8000

Pages
  /              compose: leads + intent -> agent writes, every fact sourced
  /ask           simple page: "What are you looking for?"
  /architecture  step-by-step architecture (for the video)
  /comparison    same brief, plain model vs our agent (for the slides)

The pages never call models themselves. They start runs and read the event logs.
"""
from __future__ import annotations

import json
import threading

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core import config, memory, registry
from core.events import new_run, read_events
from qa import claims, slop
from service import ask as svc
from service import agents as agents_svc
from service import workspace

app = FastAPI(title="Shakespeare: self-improving writing agents")
UI = config.ROOT / "ui"


class Req(BaseModel):
    request: str
    lead: str | None = None


class Edit(BaseModel):
    agent: str
    brief: str
    original: str
    edited: str


class Engagement(BaseModel):
    agent: str
    brief: str
    text: str
    impressions: int
    engagements: int


class Text(BaseModel):
    text: str


class NewProject(BaseModel):
    name: str


class NewItem(BaseModel):
    project: str
    kind: str = "email"
    name: str
    title: str = ""
    note: str = ""
    suggest: str = ""


class HistoryUpdate(BaseModel):
    status: str | None = None
    text: str | None = None


def _start(kind: str, text: str, **kw) -> dict:
    run_id = new_run(kind, text)
    kw = {k: v for k, v in kw.items() if v is not None}

    def go():
        try:
            svc.ask(text, run_id, **kw)
        except Exception as e:  # already logged as an event
            print("run failed:", e)

    threading.Thread(target=go, daemon=True).start()
    return {"run_id": run_id}


@app.post("/api/ask")
def api_ask(r: Req):
    return _start("ask", r.request, lead_id=r.lead)


@app.post("/api/compare")
def api_compare(r: Req):
    return _start("compare", r.request, compare=True, lead_id=r.lead)


@app.get("/api/leads")
def api_leads():
    return svc.leads()


@app.get("/api/workspace")
def api_workspace():
    return workspace.load()


@app.post("/api/projects")
def api_new_project(p: NewProject):
    return workspace.add_project(p.name)


@app.post("/api/items")
def api_new_item(i: NewItem):
    return workspace.add_item(i.project, i.kind, i.name, i.title, i.note, i.suggest)


@app.get("/api/history")
def api_history(project: str | None = None, item: str | None = None):
    return workspace.history(project, item)


@app.post("/api/history/{hid}")
def api_history_update(hid: str, u: HistoryUpdate):
    return workspace.update_history(hid, **{k: v for k, v in u.model_dump().items() if v is not None})


@app.get("/api/runs/{run_id}/events")
def api_events(run_id: str, since: int = 0):
    return read_events(run_id, since)


@app.post("/api/feedback/edit")
def api_edit(e: Edit):
    return svc.log_edit(e.agent, e.brief, e.original, e.edited)


@app.post("/api/feedback/engagement")
def api_engagement(e: Engagement):
    return svc.log_engagement(e.agent, e.brief, e.text, e.impressions, e.engagements)


@app.get("/api/learning/{agent}")
def api_learning(agent: str):
    return svc.learning(agent)


@app.post("/api/score")
def api_score(t: Text):
    s = slop.score(t.text)
    return {"text": t.text, "slop": s["score"], "hits": s["hits"],
            "unsupported": claims.check(t.text, memory.load_facts())["unsupported"]}


@app.get("/api/agents")
def api_agents():
    reg = registry.load()
    for name, m in reg.items():
        try:
            m["signal"] = svc.learning_signal(registry.load_module(name)["spec"])
        except FileNotFoundError:
            m["signal"] = "edits"
    return reg


@app.get("/api/agents/detail")
def api_agents_detail():
    return agents_svc.detail()


@app.get("/api/status")
def api_status():
    return {"mock": config.MOCK, "brand": config.BRAND_NAME, "agent_model": config.AGENT_MODEL,
            "writer_model": config.WRITER_MODEL, "writer_base_url": config.WRITER_BASE_URL or "openai",
            "memory": memory.backend()}


@app.get("/api/bench")
def api_bench():
    p = config.BENCH_DIR / "results.json"
    return JSONResponse(json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})


@app.get("/")
def index():
    return FileResponse(UI / "index.html")


@app.get("/agents")
def agents_page():
    return FileResponse(UI / "agents.html")


@app.get("/ask")
def ask_page():
    return FileResponse(UI / "ask.html")


@app.get("/architecture")
def architecture():
    return FileResponse(UI / "architecture.html")


@app.get("/comparison")
def comparison():
    return FileResponse(UI / "comparison.html")


app.mount("/ui", StaticFiles(directory=UI), name="ui")

if __name__ == "__main__":
    print(f"MOCK mode: {config.MOCK}  ·  open http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
