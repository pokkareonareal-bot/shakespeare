# training/: how an agent improves (Stages 7–8)

**Status: the data capture, example selection, pair building and eval gate run today. The LoRA training step is written and needs a GPU; it was not run during the hackathon, so no model weights have changed. `outcomes_simulated.jsonl` and `pairs.jsonl` are simulated sample data that show the pair format.**

```
writer approves a post  -> logs impressions + likes   -> training/feedback/engagement.jsonl
writer edits an email   -> edited beats draft         -> training/feedback/edits.jsonl

today (no GPU)
  core/learning.py      above-average posts and the latest edits go into the agent's
                        next prompt as examples

with a GPU
  make_pairs.py         posts on the same brief: when one has a significantly higher
                        engagement rate (z >= 1.64) it is "chosen", the other "rejected";
                        weight = min(1, z / 3), so more engagement evidence moves the
                        weights more. Edits: edited = chosen, draft = rejected.
                        A winner must also pass the slop bar and the claim check, so the
                        model is never trained on clickbait or invented facts.
  train_lora_dpo.py     LoRA (r=16, all linear layers) on an open model with TRL's
                        DPOTrainer; pairs are repeated in proportion to their weight
  eval_gate.py          slop, unsupported claims, diversity, voice drift vs the current
                        adapter -> promote or roll back (adapters.json)
```

## Run

```bash
python -m training.cycle        # builds the pairs; trains if a GPU with torch + trl + peft is present,
                                # otherwise prints the exact training command
python -m training.make_pairs --engagement training/feedback/engagement.jsonl
python -m training.make_pairs --edits training/feedback/edits.jsonl
pip install "trl>=1.19" "peft>=0.22" transformers datasets accelerate torch
python -m training.train_lora_dpo --base Qwen/Qwen2.5-3B-Instruct --pairs training/pairs_engagement.jsonl \
    --out training/adapters/instagram-captions-v1                     # needs a GPU
python -m training.eval_gate --module instagram-captions --version v1 --signal engagement \
    --current outputs_v0.jsonl --candidate outputs_v1.jsonl
```

Serve the base model with the adapter behind an OpenAI-compatible endpoint (for example vLLM with LoRA enabled) and set `WRITER_BASE_URL` / `WRITER_MODEL`. Nothing else in the system changes: each agent's `config.json` has an `adapter` field for its own LoRA.

## Why this split

- **Facts live in memory (GBrain), never in weights.** They change and must be correctable.
- **Voice and "what works" live in the LoRA.** One thin adapter per agent, per company.
- **Engagement is noisy**, so pairs need the same brief, a minimum number of impressions and a significant difference before they count.

## Risks this is designed against

Too little data per brand (examples in the prompt work from the first post; pairs wait for evidence), clickbait (winners must pass slop and claim checks), mode collapse (distinct-2 gate), voice drift (sentence-length gate, writer review), a bad adapter (eval gate rolls it back).
