import json

from core import learning, registry
from factory.pipeline import hire
from factory.review_agent import GUARD
from service import ask as svc
from service import workspace


def test_factory_builds_reviews_tests_and_deploys(sandbox):
    res = hire("We need a cold sales email writer for office managers")
    assert res["passed"]
    entry = registry.load()["cold-sales-email"]
    assert all(entry["review"].values()), entry["review"]          # Stage 5: review + injection test
    template = (sandbox / "modules" / "cold-sales-email" / "prompt.md").read_text()
    assert GUARD.search(template) and "{facts}" in template
    events = [json.loads(l) for l in next((sandbox / "runs").iterdir()).joinpath("events.jsonl").read_text().splitlines()]
    stations = [e["station"] for e in events]
    for s in ("spec", "build", "review", "audition", "deploy"):
        assert s in stations


def test_text_factory_drafts_compete_until_one_passes(sandbox):
    r = svc.ask("mention her move and offer a tasting box", lead_id="lead-yuki")
    assert r["ok"] and r["passed"] and len(r["tests"]) == 6
    assert r["drafts_total"] >= 3 and r["rounds"][0]["matches"]
    assert any(sp["verified"] for sp in r["options"][0]["spans"])
    assert workspace.history()[0]["prompt"]


def test_engagement_becomes_weighted_pairs_and_examples(sandbox):
    r = svc.ask("announce the launch with the price", lead_id="post-low-tide")
    assert r["signal"] == "engagement"
    svc.log_engagement(r["agent"], r["brief"], r["text"], 1200, 96)
    out = svc.log_engagement(r["agent"], r["brief"], "A weaker caption for Low Tide.", 1100, 31)
    assert out["pairs"] == 1
    pair = learning.engagement_pairs(learning.engagement_rows(r["agent"]))[0]
    assert pair["winner"]["text"] == r["text"] and 0 < pair["weight"] <= 1
    ex = learning.exemplars(r["agent"], "engagement")
    assert [e["text"] for e in ex] == [r["text"]]                    # only the above-average post teaches


def test_edits_become_training_pairs(sandbox):
    assert svc.log_edit("cold-sales-email", "brief", "Hi Aiko, we roast on Tuesdays.", "Hi Aiko, we roast every Tuesday.")["saved"]
    assert not svc.log_edit("cold-sales-email", "brief", "same", "same")["saved"]
    assert learning.exemplars("cold-sales-email", "edits")[0]["why"].startswith("edited")
