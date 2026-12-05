"""Settings, read from .env. Every other module imports from here."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# MOCK mode: no API calls, canned outputs. On automatically when there is no key.
MOCK = os.getenv("MOCK", "").lower() in ("1", "true", "yes") or not OPENAI_API_KEY

# Model for the factory agents (router, spec, build, claim check, judges).
AGENT_MODEL = os.getenv("AGENT_MODEL", "gpt-4.1-mini")

# Model for the writing agents. Point WRITER_BASE_URL at any
# OpenAI-compatible server to run a local model, e.g. Ollama:
#   WRITER_BASE_URL=http://localhost:11434/v1   WRITER_MODEL=qwen2.5:3b
# This slot is where a per-brand LoRA adapter plugs in (see training/).
WRITER_MODEL = os.getenv("WRITER_MODEL", AGENT_MODEL)
WRITER_BASE_URL = os.getenv("WRITER_BASE_URL", "")
WRITER_API_KEY = os.getenv("WRITER_API_KEY", "")

# Baseline the audition compares against (plain model, same facts, no module).
BASELINE_MODEL = os.getenv("BASELINE_MODEL", AGENT_MODEL)

# Company memory: "gbrain", "json", or "auto" (GBrain if installed, else JSON).
MEMORY_BACKEND = os.getenv("MEMORY_BACKEND", "auto")

BRAND_NAME = os.getenv("BRAND_NAME", "Tidepool Roasters")

DATA_DIR = ROOT / "data"
BRAND_DIR = DATA_DIR / "brand"
FACTS_FILE = BRAND_DIR / "facts.json"
GBRAIN_PAGES = BRAND_DIR / "gbrain"
MODULES_DIR = ROOT / "modules"
REGISTRY_FILE = MODULES_DIR / "registry.json"
RUNS_DIR = ROOT / "runs"
BENCH_DIR = ROOT / "bench"
TRAINING_DIR = ROOT / "training"

MAX_BUILD_RETRIES = int(os.getenv("MAX_BUILD_RETRIES", "2"))
AUDITION_BRIEFS = int(os.getenv("AUDITION_BRIEFS", "3"))
