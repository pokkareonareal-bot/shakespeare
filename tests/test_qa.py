from core import memory
from core.mock import SPECS
from qa import claims, rules, slop, suite

SLOPPY = "Elevate your coffee game! Dive into the rich tapestry of flavors. It's not just coffee, it's an experience."
CLEAN = "Low Tide is here on December 12. Cold brew, steeped 18 hours, 680 yen a bottle."


def test_slop_score_separates_sloppy_from_clean():
    assert slop.score(SLOPPY)["score"] > 50
    assert slop.score(CLEAN)["score"] < 5
    assert any(h["kind"] == "not-x-but-y" for h in slop.score(SLOPPY)["hits"])


def test_claim_check_flags_numbers_and_banned_claims():
    facts = memory.load_facts()
    assert claims.check(CLEAN, facts)["unsupported"] == []
    bad = claims.check("The best cold brew in Japan, now 20% off.", facts)["unsupported"]
    assert {u["layer"] for u in bad} == {"numbers", "rules"}


def test_brand_rules_allow_signoff_but_not_claim():
    spec = SPECS["email"]
    assert rules.check("Hi Mia,\n\nBest,\nKenji", spec) == []
    assert rules.check("The best coffee in Tokyo", spec)
    assert "has an exclamation mark" in rules.check("Hello!", spec)


def test_suite_runs_six_tests_and_writes_notes():
    facts, spec = memory.load_facts(), SPECS["captions"]
    bad = suite.run(SLOPPY, facts, spec, "caption")
    assert len(bad["tests"]) == 6 and not bad["passed"] and suite.notes(bad)
    good = suite.run(CLEAN, facts, spec, "caption")
    assert good["passed"], [t for t in good["tests"] if not t["passed"]]


def test_readability_and_ai_tells():
    assert suite.flesch("We roast on Tuesday. It ships the next day.") > 70
    assert suite.ai_tells("I hope this email finds you well.", 1)
