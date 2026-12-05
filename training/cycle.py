"""One learning cycle: feedback -> weighted pairs -> LoRA (DPO) -> eval gate.

  python -m training.cycle

Steps 1-2 run anywhere. Step 3 needs a GPU with torch, trl and peft installed;
without one this prints the exact command to run on a GPU machine.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

from training import make_pairs

HERE = Path(__file__).parent
FEEDBACK = HERE / "feedback"
BASE = "Qwen/Qwen2.5-3B-Instruct"


def main() -> None:
    jobs = []
    eng, edits = FEEDBACK / "engagement.jsonl", FEEDBACK / "edits.jsonl"
    if eng.exists() and make_pairs.pairs_from_engagement(str(eng)):
        jobs.append(("engagement", HERE / "pairs_engagement.jsonl"))
    if edits.exists() and make_pairs.pairs_from_edits(str(edits)):
        jobs.append(("edits", HERE / "pairs_edits.jsonl"))
    if not jobs:
        print("No training pairs yet. Log engagement for two posts on the same brief, or approve an edited email.")
        return
    has_gpu = False
    if importlib.util.find_spec("torch") and importlib.util.find_spec("trl"):
        import torch
        has_gpu = torch.cuda.is_available()
    for signal, pairs in jobs:
        cmd = [sys.executable, "-m", "training.train_lora_dpo", "--base", BASE, "--pairs", str(pairs),
               "--out", str(HERE / "adapters" / f"{signal}-next")]
        if has_gpu:
            print(f"\nTraining the {signal} adapter...")
            subprocess.run(cmd, check=True)
            print("Next: generate outputs with the new adapter and run training.eval_gate to promote or roll back.")
        else:
            print(f"\n{signal}: pairs are ready. No GPU here, so training was not run. On a GPU machine:\n  " + " ".join(cmd))


if __name__ == "__main__":
    main()
