"""WritingBench-style score (Wu et al., 2025, arXiv:2503.05244; Apache-2.0):
https://github.com/X-PLUG/WritingBench

Query-dependent evaluation: for each request, generate 5 instance-specific
criteria (each with a 1-10 rubric), then a judge scores the response against
each criterion on a 10-point scale with a justification. Score = mean of the 5.

The judge prompt below is WritingBench's `evaluate_prompt` (prompt.py), unchanged.
WritingBench also ships a fine-tuned critic model (Qwen-7B); without a GPU we
use our OpenAI model as the LLM judge, which the paper also supports.
When comparing systems, the same 5 criteria are used for every response.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from core import config, llm

EVALUATE_SYSTEM = "You are an expert evaluator with extensive experience in evaluating response of given query."

EVALUATE_PROMPT = """Evaluate the Response based on the Query and Criteria provided following the Scoring Rules.

** Scoring Rules **

"1-2": "Low score description: Critical deficiencies and major issues that prevent adequate functionality.",
"3-4": "Below average score description: Lacking with noticeable shortcomings that impact overall effectiveness and require improvement.",
"5-6": "Average score description: Adequate but not exemplary, Baseline performance that meets essential requirements. Most models may achieve this score.",
"7-8": "Above average score description: Strong performance characterized by competent execution, though minor refinements are needed to achieve excellence.",
"9-10": "High score description: Exceptional performance with all aspects optimally addressed, demonstrating superior effectiveness and quality without any flaws."

-Provide reasons for each score by indicating specific strengths or deficiencies within the Response. Reference exact text passages to justify the score, ensuring that each reason is concrete and aligns with the criteria requirements while highlighting key gaps from the ideal answer.

-Be very STRICT and do not be misled by format or length; ensure that the Response is thoroughly evaluated beyond superficial appearances.

-Carefully discern whether the content of the Response is an illusion, appearing substantial but actually entirely fabricated.

-Sometimes the model may only provide an introduction or an overview without truly completing the query, which should be considered a failed response. Carefully discern this.

-Scoring Range: Assign an integer score between 1 to 10

** Output format **
(Remove symbols that interfere with JSON parsing, don't use " inside reason)
Return the results in the following JSON format, Only output the following JSON format and nothing else:
```json
{{
    "score": an integer score between 1 to 10,
    "reason": "Specific and detailed justification for the score using text elements."
}}

** Criteria **
```{criteria}```

** Query **
```{query}```

** Response **
```{response}```

Provide your evaluation based on the criteria restated below:

```{criteria}```

** Output format **
(Remove symbols that interfere with JSON parsing, don't use " inside reason)
Return the results in the following JSON format, Only output the following JSON format and nothing else:
```json
{{
    "score": an integer score between 1 to 10,
    "reason": "Specific and detailed justification for the score using text elements."
}}
```"""

CRITERIA_PROMPT = """You design evaluation criteria for a writing task, following the WritingBench method.
Write exactly 5 criteria specific to THIS query (its audience, purpose, format, facts and constraints),
not generic ones. Each criterion has: "name", "criteria_description", and a rubric with keys
"1-2", "3-4", "5-6", "7-8", "9-10" describing what earns that score.
Return JSON: {{"criteria": [ ...5 objects... ]}}

Query:
{query}"""

MOCK_CRITERIA = [
    {"name": "Specific to the recipient", "criteria_description": "Uses concrete details about the reader instead of generic lines."},
    {"name": "Factual grounding", "criteria_description": "Every claim is backed by the provided company facts."},
    {"name": "Clear ask", "criteria_description": "Ends with one clear, low-effort next step."},
    {"name": "Brand voice", "criteria_description": "Plain, warm, short sentences; no marketing cliches."},
    {"name": "Format and length", "criteria_description": "Matches the requested format and stays concise."},
]


def criteria_for(query: str) -> list[dict]:
    if config.MOCK:
        return MOCK_CRITERIA
    out = llm.chat_json([{"role": "user", "content": CRITERIA_PROMPT.format(query=query)}],
                        role="wb_criteria", temperature=0.2)
    crit = out.get("criteria", []) if isinstance(out, dict) else []
    return crit[:5] or MOCK_CRITERIA


def _score_one(query: str, response: str, criterion: dict) -> dict:
    if config.MOCK:  # clearly fake, deterministic placeholder
        from qa import slop
        s = slop.score(response)["score"]
        return {"name": criterion["name"], "score": max(1, min(10, round(8.5 - s / 12))), "reason": "mock"}
    prompt = EVALUATE_PROMPT.format(criteria=json.dumps(criterion, ensure_ascii=False), query=query, response=response)
    text = llm.chat([{"role": "system", "content": EVALUATE_SYSTEM}, {"role": "user", "content": prompt}],
                    role="wb_judge", temperature=0)
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        d = {}
    return {"name": criterion.get("name", ""), "score": int(d.get("score", 0) or 0), "reason": d.get("reason", "")}


def evaluate(query: str, response: str, criteria: list[dict] | None = None) -> dict:
    criteria = criteria or criteria_for(query)
    with ThreadPoolExecutor(max_workers=5) as ex:
        scores = list(ex.map(lambda c: _score_one(query, response, c), criteria))
    valid = [s["score"] for s in scores if s["score"]]
    return {"score": round(sum(valid) / max(len(valid), 1), 1), "criteria": scores,
            "judge": "mock" if config.MOCK else config.AGENT_MODEL}


if __name__ == "__main__":
    import sys
    q = "Cold email to an office manager whose team just moved offices"
    print(evaluate(q, " ".join(sys.argv[1:]) or "Hi Yuki, congrats on the move. Could I drop off a tasting box Friday?"))
