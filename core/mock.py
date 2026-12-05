"""Canned responses so the whole pipeline and UI run without an API key.
The UI shows a MOCK banner whenever this is active. Never record a demo in mock mode."""
from __future__ import annotations

import itertools
import json

_counter = itertools.count()


def _text(messages: list[dict]) -> str:
    return "\n".join(m.get("content", "") for m in messages)


def _kind(t: str) -> str:
    t = t.lower()
    if "caption" in t or "instagram" in t:
        return "captions"
    return "email" if ("email" in t or "outreach" in t or "sales" in t) else "captions"


def _key_text(role: str, messages: list[dict]) -> str:
    """The part of the prompt that says which module this is."""
    full = _text(messages)
    if role == "spec":
        for line in full.splitlines():
            if line.startswith("Request:"):
                return line
    if role == "build":
        return full.split('"task"')[1][:120] if '"task"' in full else full
    if role == "write":
        return messages[0].get("content", "")
    if role == "baseline":
        return full.splitlines()[0]
    return full


SPECS = {
    "captions": {
        "name": "instagram-captions", "title": "Instagram captions",
        "task": "an Instagram caption", "channel": "instagram",
        "inputs": ["brief"], "output_format": "One caption, 1-3 short sentences, up to 3 hashtags at the end.",
        "brand_rules": {"banned_words": ["artisanal", "elevate", "unlock", "journey", "game-changer", "indulge", "curated", "organic", "best"],
                        "max_words": 45, "allow_exclamation": False, "allow_emoji": False, "must_include": [], "other": []},
        "fact_tags": ["product", "cold-brew", "launch", "price"],
        "metric": "saves and shares per 1,000 impressions",
        "quality_bar": {"max_slop": 20, "max_unsupported_claims": 0},
        "test_briefs": ["Announce the Low Tide cold brew launch.", "Remind people Low Tide is on sale this weekend.",
                        "A caption for a photo of the roaster on Tuesday morning.", "Explain why Low Tide is steeped for 18 hours.",
                        "Tell people about returning bottles to the shop."],
        "n_variants": 3,
    },
    "email": {
        "name": "cold-sales-email", "title": "Cold sales emails",
        "task": "a cold sales email to an office manager", "channel": "email",
        "inputs": ["brief", "recipient"], "output_format": "Subject line, then a 60-110 word email, one clear ask.",
        "brand_rules": {"banned_words": ["artisanal", "elevate", "unlock", "journey", "game-changer", "synergy", "seamless", "organic", "best"],
                        "max_words": 130, "allow_exclamation": False, "allow_emoji": False, "must_include": ["one clear ask"],
                        "other": ["Never open with 'I hope this email finds you well'."]},
        "fact_tags": ["b2b", "office", "sales", "offer", "proof"],
        "metric": "positive reply rate and meetings booked",
        "quality_bar": {"max_slop": 20, "max_unsupported_claims": 0},
        "test_briefs": ["Office manager at a 25-person architecture firm in Shibuya.", "Head of operations at a 60-person startup in Yokohama.",
                        "Follow-up to someone who downloaded our office coffee price sheet.", "A design agency that just moved into a new office.",
                        "HR lead planning a return-to-office week."],
        "n_variants": 3,
    },
}

TEMPLATE = """Write {format}

Brief: {brief}

Facts you may use (use only these; do not invent anything):
{facts}

Rules:
{rules}

Voice: plain, warm, a little dry. Short sentences. Sound like the roaster at the counter, not an ad.
Lead with the most concrete fact. Cut any sentence that could be about any coffee brand.
"""

DRAFTS = {
    "captions": {
        "clean": ["Low Tide is here on December 12. Cold brew, steeped 18 hours, 680 yen a bottle. Still tastes like our coffee, just colder. #cold brew #kamakura",
                  "We steep it for 18 hours so you don't have to wait. Low Tide cold brew, 680 yen, from December 12. #lowtide #kamakura",
                  "Cocoa, red apple, and a clean finish. Low Tide is our new cold brew, out December 12. Bring the bottle back for 50 yen. #lowtide"],
        "rough": ["Elevate your mornings with Low Tide, a testament to 18 hours of patience. 680 yen from December 12. #lowtide"],
        "baseline": ["Elevate your coffee game! Dive into the rich tapestry of flavors in our new Low Tide cold brew. It's not just coffee, it's an experience. Perfect for those busy mornings, crafted with passion and love. Grab yours today! #CoffeeLovers #ColdBrew #Artisanal",
                     "Say hello to Low Tide! Our meticulously crafted cold brew is a true game-changer, delivering a smooth, bold taste that will awaken your senses. Whether you're working from home or on the go, unlock the perfect blend of flavor and convenience!"],
    },
    "email": {
        "clean": ["Subject: Coffee for 20 people, 18,000 yen a month\n\nHi Aiko,\n\nWe roast on Tuesdays and Fridays in Kamakura and deliver to offices in Tokyo the next day. The Office Plan covers about 20 people for 18,000 yen a month.\n\nMinato Design Studio switched in May and spends 22% less on coffee now.\n\nCould I send you a free two-week trial for your team? I'd just need a delivery address.\n\nKenji\nTidepool Roasters"],
        "rough": ["Subject: Elevate your office coffee\n\nHi Aiko,\n\nI hope this email finds you well. We help offices unlock better coffee with a seamless monthly plan: 18,000 yen for about 20 people.\n\nCould I send you a free two-week trial?\n\nKenji"],
        "baseline": ["Subject: Elevate Your Office Coffee Experience!\n\nHi there,\n\nI hope this email finds you well! In today's fast-paced world, great coffee isn't just a perk, it's a necessity. At Tidepool Roasters, we're passionate about delivering a seamless, game-changing coffee experience that will revolutionize your workplace.\n\nOur premium, organic beans are the best in Japan, and our Office Plan unlocks unparalleled value for teams of all sizes. Let's hop on a quick call to explore how we can elevate your team's daily journey!\n\nBest regards,\nThe Tidepool Team"],
    },
}


def respond(role: str, messages: list[dict]) -> str:
    t = _text(messages)
    kind = _kind(_key_text(role, messages))
    i = next(_counter)
    if role == "spec":
        return json.dumps(SPECS[kind])
    if role == "build":
        return TEMPLATE
    if role == "write":
        pool = DRAFTS[kind]["clean"] if "Audition notes" in t else (DRAFTS[kind]["rough"] + DRAFTS[kind]["clean"][:1])
        return pool[i % len(pool)]
    if role == "baseline":
        pool = DRAFTS[kind]["baseline"]
        return pool[i % len(pool)]
    return "{}"
