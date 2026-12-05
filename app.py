"""Web server for the UI. Run:  python app.py   then open http://localhost:8000

The UI never calls models itself. It starts runs and reads their event logs.
"""
from __future__ import annotations

import json
import threading

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from conductor.conductor import perform
from core import config, memory, registry
from core.events import new_run, read_events
from factory.pipeline import hire

app = FastAPI(title="Shakespeare: a writing orchestra")
UI = config.ROOT / "ui"


class Req(BaseModel):
    request: str


def _start(kind: str, fn, text: str) -> dict:
    run_id = new_run(kind, text)

    def go():
        try:
            fn(text, run_id)
        except Exception as e:  # already logged as an event
            print("run failed:", e)

    threading.Thread(target=go, daemon=True).start()
    return {"run_id": run_id}


@app.post("/api/hire")
def api_hire(r: Req):
    return _start("hire", hire, r.request)


@app.post("/api/perform")
def api_perform(r: Req):
    return _start("perform", perform, r.request)


@app.get("/api/runs/{run_id}/events")
def api_events(run_id: str, since: int = 0):
    return read_events(run_id, since)


@app.get("/api/modules")
def api_modules():
    return registry.load()


@app.get("/api/status")
def api_status():
    return {"mock": config.MOCK, "brand": config.BRAND_NAME, "agent_model": config.AGENT_MODEL,
            "writer_model": config.WRITER_MODEL, "writer_base_url": config.WRITER_BASE_URL or "openai",
            "memory": memory.backend()}


def _json_file(path):
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})


@app.get("/api/bench")
def api_bench():
    return _json_file(config.BENCH_DIR / "results.json")


@app.get("/api/rehearsals")
def api_rehearsals():
    return _json_file(config.TRAINING_DIR / "adapters.json")


@app.get("/")
def index():
    return FileResponse(UI / "index.html")


@app.get("/architecture")
def architecture():
    return FileResponse(UI / "architecture.html")


app.mount("/ui", StaticFiles(directory=UI), name="ui")

if __name__ == "__main__":
    print(f"MOCK mode: {config.MOCK}  ·  open http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
