"""The factory line: hire a new musician.
  spec (Stage 1) -> build (Stage 3) -> audition (Stage 4) -> deploy (Stage 6)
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
from .spec_agent import write_spec


def hire(request: str, run_id: str | None = None) -> dict:
    run_id = run_id or new_run("hire", request)
    emit(run_id, "run", "start", f"Hiring: {request}", data={"mock": config.MOCK})
    try:
        spec = write_spec(request, run_id)
        notes, report = None, None
        for attempt in range(1, config.MAX_BUILD_RETRIES + 2):
            module = build(spec, notes, attempt, run_id)
            report = audition(spec["name"], module, run_id)
            if report["passed"]:
                entry = deploy(spec, report, run_id)
                emit(run_id, "run", "end", "Hired", data={"module": entry})
                return {"run_id": run_id, "passed": True, "module": entry, "report": report}
            notes = report["notes"]
        emit(run_id, "run", "end", "Not hired: failed every audition", data={"report": report})
        return {"run_id": run_id, "passed": False, "report": report}
    except Exception as e:
        emit(run_id, "run", "fail", f"Error: {e}")
        raise


if __name__ == "__main__":
    print(hire(" ".join(sys.argv[1:]) or "We need an Instagram caption writer")["run_id"])
