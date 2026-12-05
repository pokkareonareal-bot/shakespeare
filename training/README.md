# training/: how a musician learns from results (Stages 7–8)

**Status: designed and coded, not trained during the hackathon (no GPU). Everything in `outcomes_simulated.jsonl` and `adapters.json` is simulated and labeled so in the UI.**

```
real outcomes (replies, saves, meetings)  ← randomized tests only
   → make_pairs.py      significant winner vs loser on the same brief → DPO pairs
                         (winner must pass slop bar + claim check: no training on clickbait or invented facts)
   → train_lora_dpo.py  LoRA (r=16) on an open model with TRL's DPOTrainer
   → eval_gate.py       slop, unsupported claims, diversity, voice drift vs the current adapter
   → promote or roll back (adapters.json), then a bandit splits live traffic between versions
```

## Why this split

- **Facts live in memory (GBrain), never in weights.** They change and must be correctable.
- **Voice and "what works" live in the LoRA.** Fine-tuning beats prompting for style, and small models trained this way can compete on writing.
- **Each brand gets a thin adapter**; a shared performance adapter can pool outcome data across clients with permission.

## Run

```bash
python -m training.make_pairs training/outcomes_simulated.jsonl      # works now
pip install "trl>=1.19" "peft>=0.22" transformers datasets accelerate torch
python -m training.train_lora_dpo --base Qwen/Qwen2.5-3B-Instruct --pairs training/pairs.jsonl \
    --out training/adapters/cold-sales-email-v1                       # needs a GPU
python -m training.eval_gate --module cold-sales-email --version v1 \
    --current outputs_v0.jsonl --candidate outputs_v1.jsonl           # works now
```

Serve the base model with the adapter behind an OpenAI-compatible endpoint (for example vLLM with LoRA enabled) and set `WRITER_BASE_URL` / `WRITER_MODEL`. The rest of the orchestra doesn't change.

## Known risks this is designed against

Too little data per brand (pool + thin adapters), clickbait (winner must pass slop and claim checks; optimize down-funnel metrics), mode collapse (distinct-2 gate), voice drift (sentence-length gate, human review), delayed results (bandit before retraining).
