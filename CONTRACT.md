# Contract: how the pieces connect

Change these only together. Everything else is free to change.

## Who owns what

| Folder | Owner | What |
|---|---|---|
| `factory/` | Person A | Spec, build, test, deploy: the software factory |
| `core/`, `qa/`, `bench/` | Person B | Memory (GBrain/JSON), runtime, slop score, claim check, test (audition), benchmark |
| `service/`, `ui/`, `app.py`, `training/` | Claude | Ask flow (route, write, clean once, learning signals), pages, LoRA/DPO training code |

`conductor/` is the older multi-agent entry point; the UI now uses `service/ask.py`.

Only edit your own folders. Pull before you push.

## 1. Module = a folder

```
modules/<name>/spec.json     written by spec agent
modules/<name>/prompt.md     template with {brief} {facts} {rules} {format}
modules/<name>/config.json   temperature, n_variants, writer model, adapter (LoRA slot)
modules/registry.json        deployed modules (the seating chart)
```

## 2. spec.json

```json
{
  "name": "cold-sales-email",
  "title": "Cold sales emails",
  "task": "a cold sales email to an office manager",
  "channel": "email",
  "inputs": ["brief"],
  "output_format": "Subject line, then a 60-110 word email, one clear ask.",
  "brand_rules": {"banned_words": [], "max_words": 130, "allow_exclamation": false,
                  "allow_emoji": false, "must_include": [], "other": []},
  "fact_tags": ["b2b", "office", "sales"],
  "metric": "positive reply rate",
  "quality_bar": {"max_slop": 20, "max_unsupported_claims": 0},
  "test_briefs": ["...5 briefs..."],
  "n_variants": 3
}
```

## 3. Functions

```python
core.memory.search(query, tags=None, k=8) -> (list[Fact], backend_used)
core.runtime.run_module(name, brief, n=None, run_id=None, module=None)
    -> {"module", "brief", "messages", "facts", "drafts": [str]}
core.runtime.run_baseline(spec, brief, facts) -> str          # plain model, same facts
qa.slop.score(text) -> {"score": 0-100, "score_eqbench_lists", "hits": [{start,end,text,kind}], ...}
qa.claims.check(text, facts) -> {"claims": [...], "unsupported": [{claim, why, layer}]}
qa.audition.audition(name, module, run_id) -> {"passed", "slop", "baseline_slop",
    "unsupported_claims", "baseline_unsupported_claims", "violations", "notes": [str]}
factory.pipeline.hire(request, run_id=None) -> {"run_id", "passed", "module", "report"}
factory.pipeline.hire(request, run_id=None, nested=False)   # nested=True inside another run
service.ask.ask(request, run_id=None, compare=False) -> {"agent", "signal", "text", "slop", "hits",
    "unsupported", "violations", "facts", ["baseline"]}
service.ask.log_edit(agent, brief, original, edited)          # -> training/feedback/edits.jsonl
service.ask.log_engagement(agent, brief, text, impressions, engagements)  # -> training/feedback/engagement.jsonl
```

Learning signal per agent: `engagement` if the spec's channel is social (instagram, x, linkedin, tiktok...), else `edits`.

## 4. Events (the UI reads only these)

`runs/<run_id>/events.jsonl`, one JSON per line, written with `core.events.emit(run_id, station, status, title, detail, data)`.

| station | status | data |
|---|---|---|
| `run` | start / end / fail | `{mock}` |
| `factory` | start / end / fail | factory run inside an ask (does not end the run) |
| `router` | done | `{agent, new}` |
| `criteria` | done | `{criteria}` WritingBench criteria for this request |
| `attempt` | done / fail | `{n, max, passed, tests, slop, text, hits}` one per iteration |
| `compare` | done | `{ours, baseline, brief}` |
| `result` | done | the ask result |
| `spec` | start / done | `{spec}` |
| `build` | start / done | `{template, config}` |
| `audition` | start / compare / done / fail | compare: `{brief, ours, baseline, messages}`; done/fail: report |
| `deploy` | done | registry entry |
| `conductor` | start / done | `{plan: [{module, brief}]}` |
| `memory` | done | `{backend, facts}` |
| `musician` | prompt / done | prompt: `{module, messages, fact_ids}`; done: `{module, brief, drafts: [{text, slop, hits}]}` |

`ours` / `baseline` in a compare event: `{text, slop, slop_eqbench_lists, hits, unsupported, violations}`.

## 5. Files the pages read

- `bench/results.json`: aggregate bars on /comparison (written by `bench/run_bench.py`)
- `training/adapters.json`: adapter history per learning signal (`engagement`, `edits`); simulated today

## 6. bench/results.json (/comparison bars)

```json
{
  "generated_at": "2026-12-05 18:10",
  "briefs": 10,
  "systems": [
    {"name": "Shakespeare (ours)", "ours": true, "slop": 3.1, "slop_eqbench_lists": 1.2, "unsupported_claims": 0, "violations": 0},
    {"name": "GPT, plain prompt + same facts", "slop": 41.0, "slop_eqbench_lists": 12.3, "unsupported_claims": 4, "violations": 7},
    {"name": "Claude app, pasted", "slop": 18.2, "slop_eqbench_lists": 5.0, "unsupported_claims": 1, "violations": 2}
  ],
  "examples": [
    {"brief": "...", "outputs": {"Shakespeare (ours)": {"text": "...", "slop": 0, "hits": [], "unsupported": []},
                                 "GPT, plain prompt + same facts": {"text": "...", "slop": 0, "hits": [], "unsupported": []}}}
  ]
}
```
`slop` is mean `qa.slop.score(text)["score"]`; `unsupported_claims` is the total from `qa.claims.check`.
