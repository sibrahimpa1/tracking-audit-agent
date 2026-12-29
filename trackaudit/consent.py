"""Consent by region: what the tags may send for each kind of visitor, against what they did send.

Two failures, and an audit that only clicks Accept sees neither. A leak is an event sent for a
visitor who hadn't allowed it. A loss is an event held back although the region's rule allowed it.
"""
from __future__ import annotations

REGIONS = {"EEA": "EEA and UK", "US-CA": "California", "US": "Other US states"}
POLICY = {"EEA": "opt-in", "US-CA": "opt-out", "US": "notice"}
POLICIES = ("opt-in", "opt-out", "notice")
CHOICES = {"accept": "Accepts all", "analytics": "Analytics only", "reject": "Rejects", "none": "No answer", "gpc": "No answer, GPC on"}
# Share of the synthetic shop's buyers per region and choice. They add up to 1.
MIX = {"EEA": {"accept": .4712, "analytics": .031, "reject": .062, "none": .0558},
       "US-CA": {"accept": .056, "analytics": .0032, "reject": .0064, "none": .008, "gpc": .0064},
       "US": {"accept": .249, "analytics": .009, "reject": .015, "none": .027}}
NEEDS = {"ga4": "analytics_storage", "meta": "ad_storage"}


def scenarios() -> list:
    return [(r, c) for r, cs in MIX.items() for c in cs]


def allowed(policy: str, vendor: str, answer: dict, gpc: bool) -> bool:
    """answer is the visitor's own choice so far ({} before they answered), not a tag default."""
    state = answer.get(NEEDS[vendor])
    if policy == "opt-in":
        return state == "granted"
    if state == "denied" or (state is None and policy == "opt-out" and gpc and vendor == "meta"):
        return False
    return True


def judge(session: dict, policy: str) -> dict:
    """Per vendor for one simulated session: events sent, leaks and losses with their place."""
    out = {v: {"sent": 0, "leaks": [], "losses": []} for v in NEEDS}
    for s in session["steps"]:
        answers, now = [{}], {}
        for p in s["dataLayer"]:
            if str(p.get("event", "")).startswith("consent_") and isinstance(p.get("consent"), dict):
                now = {**now, **p["consent"]}
            answers.append(now)
        sent = [("ga4", h["en"], h["push"]) for h in s["hits"]] + [("meta", x["event_name"], x["push"]) for x in s["pixel"]]
        for vendor, name, push in sent:
            out[vendor]["sent"] += 1
            if not allowed(policy, vendor, answers[push + 1], session.get("gpc", False)):
                out[vendor]["leaks"].append({"step": s["step"], "event": name})
        fired = {(v, n) for v, n, _ in sent}
        for b in s.get("blocked", []):
            # a tag that waits and then fires on the same page lost nothing
            if (b["vendor"], b["event"]) not in fired and allowed(policy, b["vendor"], answers[b["push"] + 1], session.get("gpc", False)):
                loss = {"step": s["step"], "event": b["event"]}
                if loss not in out[b["vendor"]]["losses"]:
                    out[b["vendor"]]["losses"].append(loss)
    return out


def judge_traffic(capture: dict) -> dict:
    """A visit recorded on a real site, where only what left the browser is known. After a refusal
    nothing may go to Meta, and GA4 may only get pings that say analytics is denied."""
    out = {v: {"sent": 0, "leaks": [], "losses": []} for v in NEEDS}
    for s in capture["steps"]:
        for vendor, name, state in [("ga4", h["en"], h["consent"]) for h in s["hits"]] + [("meta", x["event_name"], "granted") for x in s["pixel"]]:
            out[vendor]["sent"] += 1
            if capture.get("choice") == "reject" and state != "denied":
                out[vendor]["leaks"].append({"step": s["step"], "event": name})
    return out
