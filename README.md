# Shakespeare: a writing orchestra that learns from results

**An AI software factory that builds writing agents for your company, then makes them prove they write better than a plain model.**

Each writing module is a musician: Instagram captions, cold sales emails, and so on. A **conductor** decides who plays each request. A **factory** hires new musicians on demand: it writes the part (spec), trains the player (build), auditions them against a plain model on a published slop benchmark (QA), and gives them a seat (deploy). **GBrain** is the company memory: every fact a musician uses has a source and a date.

YC Requests for Startups (Winter 2027): **LLMs That Write Well** · **Own Your Intelligence**

## Software lifecycle stages automated

| Stage | Station | Status |
|---|---|---|
| 1. Specification | Spec agent turns "we need a cold email writer" into a module spec with rules, metric and test briefs | Real |
| 3. Code generation | Build agent generates the module (prompt template + config) and rebuilds from audition notes | Real |
| 4. Testing & QA | Audition: EQ-Bench slop score, claim check against company memory, brand rules, vs plain model | Real |
| 6. Deployment | Deploy agent registers the module; conductor and API can call it | Real |
| 7–8. Operations & maintenance | Outcomes → preference pairs → LoRA (DPO) → eval gate → promote or roll back | Code in `training/`, **not trained today; results simulated** |

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # add OPENAI_API_KEY (without it: MOCK mode, canned outputs)
python app.py                 # http://localhost:8000  (architecture: /architecture)

# or from the terminal
python -m factory.pipeline "We need an Instagram caption writer"
python -m conductor.conductor "Launch week for our new cold brew"
```

### Company memory with GBrain

```bash
bun install -g github:garrytan/gbrain#stable
gbrain init --pglite --no-embedding
python -m core.memory export                  # one Markdown page per fact
gbrain import data/brand/gbrain --no-embed
```

With `MEMORY_BACKEND=auto`, the app uses GBrain when the CLI is installed and falls back to `data/brand/facts.json`.

### Local writer model

The writer slot speaks the OpenAI API, so a local model is a config change (e.g. Ollama): `WRITER_BASE_URL=http://localhost:11434/v1`, `WRITER_MODEL=qwen2.5:3b`. That slot is where per-brand LoRA adapters plug in.

## Real vs simulated

- **Real:** spec, build, audition, deploy, conductor, GBrain memory, slop score, claim check, comparison benchmark.
- **Simulated (labeled in the UI):** outcome data and the adapter history in the rehearsal strip. The training code is real and runnable on a GPU; we did not train during the hackathon.
- **Demo brand:** Tidepool Roasters is fictional.

## The benchmark

Slop score is ported from [EQ-Bench slop-score](https://github.com/sam-paech/slop-score) (MIT): 60% slop words, 25% "not X, but Y" patterns, 15% slop trigrams, normalized to the range seen on their leaderboard. We add a marketing cliché list, because their lists target fiction; `score_eqbench_lists` reports the score with their lists only. This is their formula on our briefs, not a placement on their leaderboard.

See `CONTRACT.md` for how the pieces connect.
