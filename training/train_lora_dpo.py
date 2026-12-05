"""Train a per-module LoRA adapter on an open model with DPO.

NOT RUN DURING THE HACKATHON (no GPU). Written against TRL 1.19 / PEFT 0.22.

  pip install "trl>=1.19" "peft>=0.22" transformers datasets accelerate torch
  python -m training.train_lora_dpo --base Qwen/Qwen2.5-3B-Instruct \
      --pairs training/pairs.jsonl --out training/adapters/cold-sales-email-v1

A 3B model with LoRA r=16 on a few hundred pairs fits on one 24 GB GPU.
The adapter then plugs into the writer slot (serve the base model with the
adapter, e.g. vLLM --enable-lora, and point WRITER_BASE_URL at it), and must
pass training/eval_gate.py before it is promoted.
"""
from __future__ import annotations

import argparse
import json
import math


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--pairs", default="training/pairs.jsonl")
    ap.add_argument("--out", required=True)
    ap.add_argument("--module", default=None, help="only pairs for this module")
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--lr", type=float, default=5e-6)
    ap.add_argument("--beta", type=float, default=0.1, help="DPO beta: higher stays closer to the base model")
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--max-length", type=int, default=1024)
    args = ap.parse_args()

    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import DPOConfig, DPOTrainer

    rows = [json.loads(l) for l in open(args.pairs, encoding="utf-8") if l.strip()]
    if args.module:
        rows = [r for r in rows if r.get("module") == args.module]
    # Confidence weighting: repeat high-confidence pairs (weight 1.0 -> 3 copies).
    data = []
    for r in rows:
        for _ in range(max(1, math.ceil(3 * r.get("weight", 1.0)))):
            data.append({"prompt": r["prompt"], "chosen": r["chosen"], "rejected": r["rejected"]})
    print(f"{len(rows)} pairs -> {len(data)} training rows")
    ds = Dataset.from_list(data)

    tok = AutoTokenizer.from_pretrained(args.base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    model = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.bfloat16 if bf16 else torch.float32)

    lora = LoraConfig(r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05,
                      target_modules="all-linear", task_type="CAUSAL_LM")
    cfg = DPOConfig(output_dir=args.out, num_train_epochs=args.epochs, learning_rate=args.lr,
                    beta=args.beta, max_length=args.max_length, per_device_train_batch_size=2,
                    gradient_accumulation_steps=8, logging_steps=10, save_strategy="no",
                    bf16=bf16, report_to="none")
    # ref_model=None with a peft_config: TRL uses the base model (adapter off) as the reference.
    trainer = DPOTrainer(model=model, ref_model=None, args=cfg, train_dataset=ds,
                         processing_class=tok, peft_config=lora)
    trainer.train()
    trainer.save_model(args.out)
    print(f"adapter saved to {args.out}. Next: python -m training.eval_gate ...")


if __name__ == "__main__":
    main()
