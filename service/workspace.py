"""Projects, the items inside them (an email to a lead, a post, a campaign),
and the history of everything generated, with the prompt that produced it.

data/workspace.json   projects -> items   (seeded, editable from the UI)
data/history.jsonl    one line per generated result (gitignored)
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid

from core import config

WS = config.DATA_DIR / "workspace.json"
HIST = config.DATA_DIR / "history.jsonl"
_lock = threading.Lock()

KINDS = {"email": "What should this email do?", "post": "What should this post do?",
         "doc": "What should this piece do?"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or uuid.uuid4().hex[:6]


def load() -> dict:
    return json.loads(WS.read_text(encoding="utf-8")) if WS.exists() else {"projects": []}


def save(ws: dict) -> None:
    WS.write_text(json.dumps(ws, indent=2, ensure_ascii=False), encoding="utf-8")


def add_project(name: str) -> dict:
    with _lock:
        ws = load()
        p = {"id": "p-" + _slug(name) + "-" + uuid.uuid4().hex[:4], "name": name.strip(), "items": []}
        ws["projects"].append(p)
        save(ws)
        return p


def add_item(project_id: str, kind: str, name: str, title: str = "", note: str = "", suggest: str = "") -> dict:
    with _lock:
        ws = load()
        p = next(p for p in ws["projects"] if p["id"] == project_id)
        item = {"id": "i-" + _slug(name) + "-" + uuid.uuid4().hex[:4], "kind": kind if kind in KINDS else "doc",
                "name": name.strip(), "title": title.strip(), "note": note.strip(), "suggest": suggest.strip()}
        p["items"].append(item)
        save(ws)
        return item


def find_item(item_id: str | None) -> tuple[dict | None, dict | None]:
    if not item_id:
        return None, None
    for p in load()["projects"]:
        for it in p["items"]:
            if it["id"] == item_id:
                return p, it
    return None, None


def add_history(rec: dict) -> dict:
    rec = {"id": uuid.uuid4().hex[:10], "ts": time.time(), "status": "draft", **rec}
    with _lock, HIST.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def _all() -> list[dict]:
    if not HIST.exists():
        return []
    return [json.loads(l) for l in HIST.read_text(encoding="utf-8").splitlines() if l.strip()]


def history(project_id: str | None = None, item_id: str | None = None) -> list[dict]:
    rows = [r for r in _all() if (not project_id or r.get("project") == project_id)
            and (not item_id or r.get("item") == item_id)]
    return sorted(rows, key=lambda r: -r["ts"])


def update_history(hid: str, **fields) -> dict | None:
    with _lock:
        rows, hit = _all(), None
        for r in rows:
            if r["id"] == hid:
                r.update(fields)
                hit = r
        HIST.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        return hit
