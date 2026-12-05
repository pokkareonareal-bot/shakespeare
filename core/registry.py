"""The orchestra's seating chart: which musicians (modules) are deployed."""
from __future__ import annotations

import json
import time

from . import config


def load() -> dict:
    if config.REGISTRY_FILE.exists():
        return json.loads(config.REGISTRY_FILE.read_text(encoding="utf-8"))
    return {}


def save(reg: dict) -> None:
    config.MODULES_DIR.mkdir(parents=True, exist_ok=True)
    config.REGISTRY_FILE.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")


def register(name: str, entry: dict) -> dict:
    reg = load()
    prev = reg.get(name, {})
    entry = {**entry, "name": name, "version": prev.get("version", 0) + 1,
             "deployed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    reg[name] = entry
    save(reg)
    return entry


def module_dir(name: str):
    return config.MODULES_DIR / name


def load_module(name: str) -> dict:
    d = module_dir(name)
    return {"spec": json.loads((d / "spec.json").read_text(encoding="utf-8")),
            "template": (d / "prompt.md").read_text(encoding="utf-8"),
            "config": json.loads((d / "config.json").read_text(encoding="utf-8"))}
