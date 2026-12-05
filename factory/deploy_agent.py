"""Deploy agent (Stage 6: Deployment). Gives the musician a seat: registers the
module so the conductor (and other agents, via the API) can call it."""
from __future__ import annotations

from core import registry
from core.events import emit


def deploy(spec: dict, report: dict, run_id: str | None = None) -> dict:
    entry = registry.register(spec["name"], {
        "title": spec.get("title"), "task": spec.get("task"), "channel": spec.get("channel"),
        "metric": spec.get("metric"), "path": f"modules/{spec['name']}/",
        "audition": {k: report[k] for k in ("slop", "baseline_slop", "unsupported_claims",
                                             "baseline_unsupported_claims")},
    })
    emit(run_id, "deploy", "done", f"'{entry['title']}' takes a seat (v{entry['version']})", data=entry)
    return entry
