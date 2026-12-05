"""Company memory: facts with source, date and tags.

Backends
  gbrain  `gbrain search` over data/brand/gbrain/*.md (one Markdown page per fact)
  json    keyword + tag search over data/brand/facts.json
  auto    gbrain if the CLI is installed, else json

Setup GBrain (local, no API key needed for keyword search):
  bun install -g github:garrytan/gbrain#stable
  gbrain init --pglite --no-embedding
  python -m core.memory export          # writes data/brand/gbrain/*.md from facts.json
  gbrain import data/brand/gbrain --no-embed
  gbrain search "cold brew price"       # check it answers

Rule: memory returns facts and human-written examples only, never model-written
summaries (those re-import generic model style).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

from . import config


@dataclass
class Fact:
    id: str
    text: str
    source: str
    date: str
    tags: list[str]

    def line(self) -> str:
        return f"- [{self.id}] {self.text} (source: {self.source}, {self.date})"


def load_facts() -> list[Fact]:
    data = json.loads(config.FACTS_FILE.read_text(encoding="utf-8"))
    return [Fact(**f) for f in data["facts"]]


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) >= 4}


def _json_search(query: str, tags: list[str] | None, k: int) -> list[Fact]:
    facts = load_facts()
    q, t = _words(query), set(tags or [])
    scored = []
    for f in facts:
        s = 2 * len(t & set(f.tags)) + len(q & _words(f.text + " " + " ".join(f.tags)))
        if s > 0:
            scored.append((s, f))
    scored.sort(key=lambda x: -x[0])
    return [f for _, f in scored[:k]]


GBRAIN_HIT = re.compile(r"^\[[\d.]+\]\s+([\w/-]+)\s+--", re.M)


_gbrain_cache: dict[str, list[str]] = {}


def _gbrain_one(q: str) -> list[str]:
    if q not in _gbrain_cache:
        try:
            out = subprocess.run(["gbrain", "search", q], capture_output=True, text=True, timeout=20).stdout
        except Exception:
            return []
        _gbrain_cache[q] = [slug.split("/")[-1] for slug in GBRAIN_HIT.findall(out)]
    return _gbrain_cache[q]


def _gbrain_search(query: str, tags: list[str] | None, k: int) -> list[Fact]:
    """`gbrain search` for the brief and up to 3 tags, run in parallel and cached
    for the life of the server. Result lines look like `[1.22] office-plan -- ...`,
    where the slug is our fact id."""
    from concurrent.futures import ThreadPoolExecutor
    facts = {f.id: f for f in load_facts()}
    queries = [query] + list(tags or [])[:3]
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(_gbrain_one, queries))
    found: list[str] = []
    for hits in results:
        for fid in hits:
            if fid in facts and fid not in found:
                found.append(fid)
    return [facts[f] for f in found[:k]]


def backend() -> str:
    if config.MEMORY_BACKEND in ("gbrain", "json"):
        return config.MEMORY_BACKEND
    return "gbrain" if shutil.which("gbrain") else "json"


def search(query: str, tags: list[str] | None = None, k: int = 8) -> tuple[list[Fact], str]:
    """Returns (facts, backend_used)."""
    if backend() == "gbrain":
        res = _gbrain_search(query, tags, k)
        if res:
            return res, "gbrain"
        return _json_search(query, tags, k), "json (gbrain returned nothing)"
    return _json_search(query, tags, k), "json"


def rules_facts() -> list[Fact]:
    return [f for f in load_facts() if "rules" in f.tags or "voice" in f.tags]


def export_gbrain_pages() -> None:
    """Write one Markdown page per fact, with source/date/tags as frontmatter."""
    config.GBRAIN_PAGES.mkdir(parents=True, exist_ok=True)
    for f in load_facts():
        page = (f"---\ntitle: {f.id}\ntype: fact\nsource: \"{f.source}\"\ndate: {f.date}\n"
                f"tags: [{', '.join(f.tags)}]\n---\n\n# {f.id}\n\n{f.text}\n\n"
                f"Brand: [[{config.BRAND_NAME}]]\n")
        (config.GBRAIN_PAGES / f"{f.id}.md").write_text(page, encoding="utf-8")
    print(f"wrote {len(load_facts())} pages to {config.GBRAIN_PAGES}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "export":
        export_gbrain_pages()
    else:
        q = " ".join(sys.argv[1:]) or "cold brew price launch"
        res, used = search(q)
        print(f"backend: {used}")
        for f in res:
            print(f.line())
