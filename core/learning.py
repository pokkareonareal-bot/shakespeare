"""What the agents learn from, read from training/feedback/.

Two uses of the same data:
  today      the best-performing posts (by engagement rate) and the writer's
             latest edited emails go into the agent's prompt as examples
             (in-context learning: no weights change)
  with a GPU the same data becomes DPO preference pairs, weighted by how
             strong the engagement evidence is, and trains the agent's LoRA
             (training/make_pairs.py -> training/train_lora_dpo.py)
"""
from __future__ import annotations

import json
import math

from . import config

FEEDBACK = "feedback"
MIN_IMPRESSIONS = 30
Z_SIGNIFICANT = 1.64  # one-sided 95%


def _rows(fname: str) -> list[dict]:
    path = config.TRAINING_DIR / FEEDBACK / fname
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def engagement_rows(module: str | None = None) -> list[dict]:
    return [r for r in _rows("engagement.jsonl") if module is None or r.get("module") == module]


def edit_rows(module: str | None = None) -> list[dict]:
    return [r for r in _rows("edits.jsonl") if module is None or r.get("module") == module]


def z_score(k1: int, n1: int, k2: int, n2: int) -> float:
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) or 1e-9
    return (k1 / n1 - k2 / n2) / se


def engagement_pairs(rows: list[dict]) -> list[dict]:
    """Winner/loser pairs from posts written for the SAME brief, where the
    winner's engagement rate is significantly higher. The pair's weight grows
    with the evidence (z-score), so more engagements move the LoRA more."""
    pairs = []
    by_brief: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("sent", 0) >= MIN_IMPRESSIONS:
            by_brief.setdefault((r["module"], r["brief_id"]), []).append(r)
    for (module, brief_id), vs in by_brief.items():
        for a in vs:
            for b in vs:
                if a is b or a["text"] == b["text"]:
                    continue
                z = z_score(a["positive"], a["sent"], b["positive"], b["sent"])
                if z >= Z_SIGNIFICANT:
                    pairs.append({"module": module, "brief_id": brief_id, "brief": a["brief"],
                                  "winner": a, "loser": b, "z": round(z, 2),
                                  "weight": round(min(1.0, z / 3), 2)})
    return pairs


def exemplars(module: str, signal: str, k: int = 2) -> list[dict]:
    """Examples for the agent's prompt: top posts by engagement rate, or the
    writer's most recent edited versions."""
    out, seen = [], set()
    if signal == "engagement":
        rows = [r for r in engagement_rows(module) if r.get("sent", 0) >= MIN_IMPRESSIONS]
        rows.sort(key=lambda r: -(r["positive"] / r["sent"]))
        mean = sum(r["positive"] / r["sent"] for r in rows) / len(rows) if rows else 0
        rows = [r for r in rows if r["positive"] / r["sent"] >= mean]  # only above-average posts teach
        for r in rows:
            if r["text"] not in seen:
                seen.add(r["text"])
                out.append({"text": r["text"],
                            "why": f"{r['positive'] / r['sent'] * 1000:.0f} engagements per 1,000 impressions"})
    else:
        for r in reversed(edit_rows(module)):
            if r["edited"] not in seen:
                seen.add(r["edited"])
                out.append({"text": r["edited"], "why": "edited and approved by the writer"})
    return out[:k]


def summary(module: str, signal: str) -> dict:
    eng, edits = engagement_rows(module), edit_rows(module)
    return {"signal": signal, "engagement_results": len(eng), "engagement_pairs": len(engagement_pairs(eng)),
            "edit_pairs": len(edits), "examples_in_prompt": len(exemplars(module, signal))}
