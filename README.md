# Shakespeare: self-improving writing agents, built by a software factory

**Ask for any piece of writing. If no agent can write it yet, a software factory builds, reviews, tests and deploys one. Every agent writes from company facts, every draft is tested like code and has to beat other drafts, and agents keep improving from real results: posts from engagement, emails from the writer's edits.**

YC Requests for Startups (Winter 2027): **LLMs That Write Well** · **Own Your Intelligence**

Built at c0mpiled-15: SanFransokyo #3 (Tokyo, December 5, 2026). Theme: Software Factory.

## How it works

1. **Ask**: pick an email or post in a project and say what it should do ("mention her office move and offer a free tasting box").
2. **Route**: the router finds the agent for that kind of writing.
3. **Build if needed**: with no agent yet, the software factory builds one: spec → build → review and security → test → deploy. A failed review or test goes back to build with notes.
4. **Write**: the agent writes from facts in company memory (GBrain), each with a source and a date.
5. **Drafts compete (the text factory)**: round 1 writes 3 drafts. Each runs a 6-test suite, like code in CI, and they go head-to-head: fewer failing tests wins, and ties go to a pairwise judge on this request's WritingBench criteria. In each later round, two challengers try to beat the champion: a rewrite built from its failing tests and a fresh draft that avoids them. It stops when the champion passes all 6 tests, or after 6 rounds with the failing tests shown.
6. **Approve**: every fact in the result is underlined and traced to its source. The writer edits and approves.
7. **Learn**: posts log engagement, emails keep the writer's edits. The best of both feed the agent's next prompt today, and become weighted training pairs for its LoRA.

## Architecture

```mermaid
flowchart TD
  REQ["Request: what should this email or post do?"] --> ROUTER["Router"]
  ROUTER -->|"agent exists"| AGENT["Writing agent: prompt + LoRA adapter slot"]
  ROUTER -->|"no agent yet"| SPEC

  subgraph FACTORY["Software factory: builds new agents"]
    SPEC["1 Spec"] --> BUILD["3 Build"] --> REVIEW["5 Review + security"] --> TEST["4 Test"] --> DEPLOY["6 Deploy"]
    TEST -.->|"fail: notes"| BUILD
    REVIEW -.->|"fail: notes"| BUILD
  end
  DEPLOY --> AGENT

  MEMORY[("Company memory: GBrain, facts with source and date")] --> AGENT
  AGENT --> DRAFTS

  subgraph TEXT["Text factory: runs on every request"]
    DRAFTS["3 drafts"] --> SUITE["6 tests: brand rules, facts, slop, AI tells, readability, WritingBench"]
    SUITE --> MATCH["Head-to-head"] --> CHAMP["Champion"]
    CHAMP -.->|"fails a test: rewrite, up to 6 rounds"| DRAFTS
  end
  MEMORY -.->|"claim check"| SUITE
  CHAMP --> APPROVE["Writer edits and approves"]

  subgraph LEARN["Self-improvement loop"]
    SIGNALS["Signals: engagement on posts, writer edits on emails"]
    SIGNALS --> EXAMPLES["Best posts and edits become examples in the next prompt (works today)"]
    SIGNALS --> PAIRS["DPO pairs, weighted by engagement evidence"]
    PAIRS --> LORA["LoRA training with DPO (needs a GPU, not run today)"]
    LORA --> GATE["Eval gate: slop, claims, diversity, voice"]
    GATE -.->|"roll back"| LORA
  end
  APPROVE --> SIGNALS
  EXAMPLES --> AGENT
  GATE -->|"promote new adapter"| AGENT
```

| Part | Code |
|---|---|
| Router, text factory, learning signals | `service/ask.py` |
| Software factory: spec, build, review, test, deploy | `factory/` (`pipeline.py` runs the line), `qa/audition.py` |
| Company memory (GBrain or JSON) | `core/memory.py`, `data/brand/` |
| The 6 tests, head-to-head judge | `qa/suite.py`, `qa/slop.py`, `qa/claims.py`, `qa/writingbench.py`, `qa/arena.py` |
| Examples from engagement and edits, weighted pairs | `core/learning.py` |
| LoRA + DPO training, eval gate, one-command cycle | `training/train_lora_dpo.py`, `training/eval_gate.py`, `training/cycle.py` |
| The LoRA slot in each agent | `adapter` in `modules/<agent>/config.json`; writer endpoint in `.env` (`WRITER_BASE_URL`, `WRITER_MODEL`) |
| Agents written by the factory | `modules/` |

## Software lifecycle stages automated

| Stage | Station | Status |
|---|---|---|
| 1. Specification | Spec agent turns a request into an agent spec: rules, metric, learning signal, test briefs | Real |
| 3. Code generation | Build agent generates the agent (prompt template + config) and rebuilds from review and test notes | Real |
| 5. Code review & security | Review agent checks every build: placeholders, no secrets, an injection guard, and a red-team prompt-injection test | Real |
| 4. Testing & QA | New agents are tested on 3 briefs. Every draft runs a 6-test suite; drafts compete head-to-head for up to 6 rounds | Real |
| 6. Deployment | Deploy agent registers the agent; the router and API can call it | Real |
| 7. Operations & monitoring | Engagement (posts) and writer edits (emails) are captured per agent | Real |
| 8. Maintenance | Top-performing posts and edited emails feed the next prompt. The same data becomes engagement-weighted DPO pairs for each agent's LoRA, gated by an eval that promotes or rolls back | Prompt examples and pair-building real; **LoRA training not run today (no GPU)** |

Not automated: Stage 2 (architecture).

## How this repo was built

We built the product the way the product builds agents:

1. **Spec first.** `CONTRACT.md` fixed the interfaces before the code existed.
2. **AI agents generated the code.** Three Claude sessions worked in parallel on separate folders against that contract; the commits are co-authored by Claude and link to the session. Two people directed, reviewed and tested.
3. **Automated tests on every commit.** `tests/` runs the whole factory end to end in mock mode (build, security review, tests, drafts competing, engagement pairs); `.github/workflows/ci.yml` runs it on every push.
4. **The factory builds the product's agents.** Everything under `modules/` is written by the factory at run time: specs, prompts, and the lessons from failed reviews and tests.

## How agents improve

- **Social posts learn from engagement.** After a post is approved, log impressions and likes. Posts with above-average engagement are added to the agent's next prompt as examples (works today). When two posts for the same brief differ significantly in engagement rate, they become a DPO pair, chosen = the winner, weighted by the strength of the evidence, so more engagements move the LoRA more.
- **Emails learn from edits.** Your edited version is the "chosen" text, the draft is "rejected"; your latest edits are also used as examples in the next prompt.
- `python -m training.cycle` builds the pairs and, on a GPU machine, trains the adapter (`training/train_lora_dpo.py`, TRL DPO + PEFT LoRA) and gates it (`training/eval_gate.py`).

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # add OPENAI_API_KEY (without it: MOCK mode, canned outputs)
python app.py
```

**No setup needed to look around.** GBrain is optional: the same company facts ship in `data/brand/facts.json` (25 facts, each with a source and a date), and the app uses that file automatically when GBrain is not installed. `data/brand/gbrain/` holds the same facts as the Markdown pages GBrain imports. Without an API key the app runs in mock mode with canned text, and `python -m pytest -q` runs the whole factory end to end.

- http://localhost:8000: compose. Projects are tabs across the top; each project's emails and posts are on the left (+ Add to create one); everything generated is on the right (click a card to expand it, see the prompt that produced it, and switch between earlier versions). Pick an item, say what it should do (Tab accepts the suggestion), Enter writes. Hover any underlined fact to see its source in company memory. Edit the text, then Approve: your edit becomes a training pair. Posts log engagement after approval.
- http://localhost:8000/agents: what each agent knows and learns from: its facts from company memory by topic and source, posts with logged engagement, the writer's edits shown as a diff, how the factory built it, and its LoRA status
- http://localhost:8000/architecture: step-by-step architecture (→ / space)
- http://localhost:8000/comparison: same brief, plain model vs our agent, plus a column to paste and score any other model's output

Terminal: `python -m service.ask "Cold email to an office manager in Shibuya"`

### Company memory with GBrain

```bash
bun install -g github:garrytan/gbrain#stable
gbrain init --pglite --no-embedding
python -m core.memory export                  # one Markdown page per fact
gbrain import data/brand/gbrain --no-embed
```

With `MEMORY_BACKEND=auto`, the app uses GBrain when the `gbrain` command is installed and falls back to `data/brand/facts.json`. The page header shows which one is live (GBrain or JSON). Check with `python -m core.memory "office plan price"`: the first line says `backend: gbrain`.

If `bun install -g github:...` fails, install from a clone: `git clone https://github.com/garrytan/gbrain && cd gbrain && bun install && bun link`.

### Local writer model

The writer slot speaks the OpenAI API, so a local model is a config change (e.g. Ollama): `WRITER_BASE_URL=http://localhost:11434/v1`, `WRITER_MODEL=qwen2.5:3b`. That slot is where per-agent LoRA adapters plug in (`training/`).

## Real vs not run

- **Real:** router, spec/build/review/test/deploy factory, GBrain memory, the 6-test suite, drafts competing, comparison, engagement and edit capture (`training/feedback/`), learned examples in prompts, engagement-weighted pair building, eval gate, CI.
- **Not run today:** LoRA + DPO training (`training/train_lora_dpo.py`, needs a GPU).
- **Sample data:** `training/outcomes_simulated.jsonl` and `training/pairs.jsonl` are simulated outcomes that show the pair format. Nothing in the UI is simulated.
- **Demo brand:** Tidepool Roasters is fictional.

## The test suite (`qa/suite.py`)

| Test | Passes when | Source |
|---|---|---|
| Brand rules | no banned words, within length, no "!", no emoji | agent spec |
| Facts | 0 claims that company memory doesn't back | claim check (numbers + model) |
| Slop | slop score ≤ the spec's bar (default 10) | EQ-Bench slop-score formula |
| AI tells | no "I hope this...", "In today's...", "Let's dive in", em-dash pileups, hype phrases | our list |
| Readability | Flesch reading ease ≥ 50 | Flesch (1948) |
| WritingBench | mean of 5 request-specific criteria ≥ 7/10 | WritingBench (runs only once the cheap 5 pass) |

## The benchmarks

**WritingBench** ([Wu et al., 2025](https://arxiv.org/abs/2503.05244), [repo](https://github.com/X-PLUG/WritingBench), Apache-2.0): for each request we generate 5 criteria specific to it (with 1–10 rubrics), then score the response on each with WritingBench's own judge prompt; the score is the mean. In comparisons, both responses are judged on the same 5 criteria. WritingBench also ships a fine-tuned critic model; without a GPU we use our OpenAI model as the judge (`qa/writingbench.py`).

**Slop score** is ported from [EQ-Bench slop-score](https://github.com/sam-paech/slop-score) (MIT): 60% slop words, 25% "not X, but Y" patterns, 15% slop trigrams, normalized to the range seen on their leaderboard. We add a marketing cliché list, because their lists target fiction; `score_eqbench_lists` reports the score with their lists only. This is their formula on our briefs, not a placement on their leaderboard.

See `CONTRACT.md` for how the pieces connect.
