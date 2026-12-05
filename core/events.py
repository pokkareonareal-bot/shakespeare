"""Event log. Every station writes what it does here; the UI only reads this.

One run = one folder runs/<run_id>/ with events.jsonl. Event fields:
  i        sequence number within the run
  ts       unix time
  station  run | lead | router | factory | spec | build | review | audition | deploy |
           memory | learning | agent | criteria | round | result | compare | writingbench
  status   start | done | fail | prompt | compare | end
  title    one short line for the UI
  detail   optional longer text
  data     optional dict (spec, prompt messages, drafts, scores...)
"""
from __future__ import annotations

import json
import threading
import time
import uuid

from . import config

_lock = threading.Lock()
_counters: dict[str, int] = {}

COLORS = {"start": "\033[36m", "done": "\033[32m", "fail": "\033[31m", "end": "\033[35m"}


def new_run(kind: str, request: str) -> str:
    run_id = time.strftime("%H%M%S-") + uuid.uuid4().hex[:4]
    d = config.RUNS_DIR / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({"id": run_id, "kind": kind, "request": request,
                                             "started": time.time(), "mock": config.MOCK}))
    return run_id


def emit(run_id: str | None, station: str, status: str, title: str,
         detail: str = "", data: dict | None = None) -> None:
    color = COLORS.get(status, "")
    print(f"{color}[{station:>9}] {status:<7}\033[0m {title}", flush=True)
    if not run_id:
        return
    with _lock:
        i = _counters.get(run_id, 0)
        _counters[run_id] = i + 1
        ev = {"i": i, "ts": time.time(), "station": station, "status": status,
              "title": title, "detail": detail, "data": data or {}}
        path = config.RUNS_DIR / run_id / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def read_events(run_id: str, since: int = 0) -> list[dict]:
    path = config.RUNS_DIR / run_id / "events.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            ev = json.loads(line)
            if ev["i"] >= since:
                out.append(ev)
    return out
