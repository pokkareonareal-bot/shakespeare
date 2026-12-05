"""The software factory: build and deploy a new writing agent.
  spec (Stage 1) -> build (Stage 3) -> review + security (Stage 5) -> test (Stage 4) -> deploy (Stage 6)
Failed auditions loop back to build with notes, up to MAX_BUILD_RETRIES.

  python -m factory.pipeline "We need a cold sales email writer"
"""
from __future__ import annotations

import sys

from core import config
from core.events import emit, new_run
from qa.audition import audition

from .build_agent import build
from .deploy_agent import deploy
from .review_agent import review
from .spec_agent import write_spec


def hire(request: str, run_id: str | None = None, nested: bool = False) -> dict:
    """nested=True when called inside another run (service.ask): the factory's
    start/end events then don't end the outer run."""
    run_id = run_id or new_run("hire", request)
    top = "factory" if nested else "run"
    emit(run_id, top, "start", f"Deploying an agent for: {request}", data={"mock": config.MOCK})
    try:
        spec = write_spec(request, run_id)
        notes, report = None, None
        for attempt in range(1, config.MAX_BUILD_RETRIES + 2):
            module = build(spec, notes, attempt, run_id)
            rev = review(spec, module, run_id)
            report = audition(spec["name"], module, run_id)
            report["review"] = {c["name"]: c["passed"] for c in rev["checks"]}
            report["notes"] = rev["notes"] + report["notes"]
            report["passed"] = report["passed"] and rev["passed"]
            if report["passed"]:
                entry = deploy(spec, report, run_id)
                emit(run_id, top, "end", "Deployed", data={"module": entry})
                return {"run_id": run_id, "passed": True, "module": entry, "report": report}
            notes = report["notes"]
        # Don't dead-end: deploy the last build, flagged, so the request still gets written.
        entry = deploy(spec, report, run_id)
        emit(run_id, top, "end", "Deployed below the bar (best build after all retries)",
             data={"module": entry, "report": report})
        return {"run_id": run_id, "passed": False, "module": entry, "report": report}
    except Exception as e:
        emit(run_id, top, "fail", f"Error: {e}")
        raise


if __name__ == "__main__":
    print(hire(" ".join(sys.argv[1:]) or "We need an Instagram caption writer")["run_id"])
