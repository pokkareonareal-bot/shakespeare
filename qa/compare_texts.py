"""Compare finished texts on the full test suite, judged the same way.

  python -m qa.compare_texts --query "Cold sales email to Mia Sato, Ops lead, Hachi. Goal: ..." \
      bench/samples/mia_shakespeare.txt bench/samples/mia_claude_opus.txt

Every text gets the same 6 tests, the same 5 WritingBench criteria (written
once for the query) and the same judge model (AGENT_MODEL). The first two
texts also go head-to-head with the pairwise judge, in both orders.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from core import config, memory
from core.mock import SPECS
from qa import arena, suite, writingbench


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", required=True)
    ap.add_argument("--kind", default="email", choices=["email", "captions"])
    ap.add_argument("files", nargs="+")
    args = ap.parse_args()
    if config.MOCK:
        print("MOCK mode: set OPENAI_API_KEY in .env for real WritingBench and judge scores.\n")
    spec, facts = SPECS[args.kind], memory.load_facts()
    crit = writingbench.criteria_for(args.query)
    print("WritingBench criteria for this query:")
    for c in crit:
        print(f"  - {c.get('name')}")
    results = []
    for f in args.files:
        text = Path(f).read_text(encoding="utf-8").strip()
        r = suite.run(text, facts, spec, args.query, crit, with_wb=False)
        r = suite.add_writingbench(r, args.query, crit, spec)
        results.append((Path(f).stem, r))
        print(f"\n== {Path(f).stem} ({len(text.split())} words): {sum(t['passed'] for t in r['tests'])}/6 tests")
        for t in r["tests"]:
            print(f"  {'PASS' if t['passed'] else 'FAIL'}  {t['name']:<12} {t['detail']}")
        for c in r["writingbench"]["criteria"]:
            print(f"        {c['score']:>2}/10  {c['name']}")
    if len(results) >= 2:
        (na, a), (nb, b) = results[0], results[1]
        wins = {na: 0, nb: 0}
        for champ, chal, nc, nh in [(a, b, na, nb), (b, a, nb, na)]:
            m = arena.match({**champ, "failed": 0}, {**chal, "failed": 0}, args.query, crit)  # judge only
            w = nc if m["winner"] == "champion" else nh
            wins[w] += 1
            print(f"\nHead-to-head ({nc} shown as champion): {w} wins · {m['reason']}")
        print(f"\nPairwise judge: {na} {wins[na]} · {nb} {wins[nb]} (both orders)")


if __name__ == "__main__":
    main()
