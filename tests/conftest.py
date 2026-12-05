"""Tests run the whole factory in MOCK mode (no API key, canned model output)."""
import os

os.environ["MOCK"] = "1"
os.environ["MEMORY_BACKEND"] = "json"

import pytest  # noqa: E402

from core import config  # noqa: E402


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    """Point every generated-file location at a temp folder."""
    from service import ask, workspace
    monkeypatch.setattr(config, "MODULES_DIR", tmp_path / "modules")
    monkeypatch.setattr(config, "REGISTRY_FILE", tmp_path / "modules" / "registry.json")
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "TRAINING_DIR", tmp_path / "training")
    monkeypatch.setattr(ask, "FEEDBACK_DIR", tmp_path / "training" / "feedback")
    monkeypatch.setattr(workspace, "HIST", tmp_path / "history.jsonl")
    return tmp_path
