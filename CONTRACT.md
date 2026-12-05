# Contract: how the pieces connect

This file was written before the code and kept current as the build went on. Each folder was built against it in a separate session.

## Folders

| Folder | What it owns |
|---|---|
| `factory/` | The software factory: spec, build, review, deploy agents and the line that runs them |
| `qa/` | The tests: slop score, claim check, brand rules, WritingBench, the 6-test suite, head-to-head judge, agent test |
| `core/` | Config, model calls, company memory (GBrain or JSON), running an agent, the event log, learning data |
| `service/` | The request flow (route, write, test, compete), projects and history, the Agents page data |
| `training/` | Pair building, LoRA + DPO training, eval gate |
| `ui/`, `app.py` | Pages and the API they call |
| `modules/` | Agents written by the factory at run time |

## 1. An agent is a folder

```
modules/<name>/spec.json     written by the spec agent
modules/<name>/prompt.md     template with {brief} {facts} {rules} {format}, plus lessons from failed reviews and tests
modules/<name>/config.json   temperature, n_variants, writer model, adapter (the LoRA slot)
modules/registry.json        deployed agents, with their review and test results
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

The learning signal follows from `channel`: social channels learn from `engagement`, everything else from `edits`.

## 3. Functions

```python
core.memory.search(query, tags=None, k=8) -> (list[Fact], backend_used)
core.runtime.run_module(name, brief, n=None, run_id=None, module=None, extra_facts=None)
    -> {"module", "brief", "messages", "facts", "drafts": [str]}
core.runtime.run_baseline(spec, brief, facts) -> str               # plain model, same facts
core.learning.exemplars(module, signal) -> [{"text", "why"}]       # examples for the next prompt
core.learning.engagement_pairs(rows) -> [{"winner", "loser", "z", "weight"}]

qa.slop.score(text) -> {"score": 0-100, "hits": [{start, end, text, kind}], ...}
qa.claims.check(text, facts) -> {"claims", "unsupported": [{claim, why, layer}]}
qa.suite.run(text, facts, spec, query, criteria=None, with_wb=True)
    -> {"tests": [{name, passed, value, detail}], "passed", "failed", "slop", "hits", ...}
qa.arena.match(champion, challenger, query, criteria) -> {"winner", "how", "reason"}
qa.audition.audition(name, module, run_id) -> {"passed", "slop", "unsupported_claims", "notes"}

factory.pipeline.hire(request, run_id=None, nested=False) -> {"run_id", "passed", "module", "report"}
factory.review_agent.review(spec, module, run_id) -> {"passed", "checks", "notes"}

service.ask.ask(request, run_id=None, compare=False, lead_id=None)
    -> {"agent", "signal", "text", "tests", "passed", "rounds", "options", "facts", ...}
service.ask.log_edit(agent, brief, original, edited)
service.ask.log_engagement(agent, brief, text, impressions, engagements)
```

## 4. Events (the pages read only these)

`runs/<run_id>/events.jsonl`, one JSON object per line, written with `core.events.emit(run_id, station, status, title, detail, data)`.

| station | status | data |
|---|---|---|
| `run` | start / end / fail | `{mock}` |
| `lead` | done | the item and its CRM facts |
| `router` | done | `{agent, new}` |
| `factory` | start / end / fail | a factory run inside a request |
| `spec` | start / done | `{spec}` |
| `build` | start / done | `{template, config}` |
| `review` | start / done / fail | `{checks, notes}` |
| `audition` | start / compare / done / fail | the agent test report |
| `deploy` | done | the registry entry |
| `memory` | done | `{backend, facts}` |
| `learning` | done | `{count, signal, why}` examples added to the prompt |
| `agent` | prompt | `{module, messages, fact_ids}` |
| `criteria` | done | WritingBench criteria for this request |
| `round` | done / fail | `{round, max, drafts, matches, champion, passed, tests, failing}` |
| `result` | done | the result |
| `compare` | done | `{ours, baseline, brief}` |
| `writingbench` | done | scores per response |

## 5. Files written at run time (not committed)

- `runs/`: event logs
- `data/history.jsonl`: everything generated, with its prompt
- `training/feedback/engagement.jsonl`, `edits.jsonl`: the learning signals
