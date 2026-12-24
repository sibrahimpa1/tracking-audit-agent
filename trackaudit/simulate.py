"""Run a GTM container over a recorded session, without GTM.

A recording holds what the site did (dataLayer pushes and fbq calls, in order) apart from what the
tags sent. That makes the container replaceable: `simulate` replays the same session through any
container and returns the GA4 hits and Meta events it would send. web/engine.js is the same engine
for the browser: the demo shop runs it as its tag manager, and the container view runs it on drafts.
tests/test_engine.py keeps the two identical and checks the result against what Chrome recorded.

What it covers: Google tags, GA4 event tags, custom HTML (the Meta base code), All Pages, DOM Ready,
Window Loaded and custom-event triggers, data layer variables, consent settings, once-per-page
firing and regional consent defaults (basic consent mode: a tag without consent sends nothing).
`unsupported` names everything else in a container, so a preview never hides what it left out.
"""
from __future__ import annotations

import json
import re

GOOGLE_TAG, GA4_EVENT, HTML = "googtag", "gaawe", "html"
CONSENT_DEFAULT = "cvt_consent_default"
BUILT_IN = {"2147479553": "gtm.js", "2147479572": "gtm.init_consent", "2147479573": "gtm.init"}
TRIGGER_EVENTS = {"PAGEVIEW": "gtm.js", "DOM_READY": "gtm.dom", "WINDOW_LOADED": "gtm.load"}
ECOMMERCE = ("currency", "value", "items", "transaction_id", "tax", "shipping", "coupon", "shipping_tier", "payment_type", "item_list_name", "item_list_id")
VAR = re.compile(r"\{\{([^{}]+)\}\}")


def param(tag: dict, key: str):
    return next((p.get("value") for p in tag.get("parameter", []) if p.get("key") == key), None)


def table(tag: dict, key: str) -> list:
    """A GTM table parameter as a list of dicts."""
    t = next((p for p in tag.get("parameter", []) if p.get("key") == key), None)
    return [{x["key"]: x.get("value") for x in row.get("map", [])} for row in (t or {}).get("list", [])]


def trigger_event(trigger: dict):
    """The dataLayer event a trigger waits for, or None when it does something else."""
    if trigger.get("type") in TRIGGER_EVENTS:
        return TRIGGER_EVENTS[trigger["type"]]
    if trigger.get("type") != "CUSTOM_EVENT":
        return None
    for f in trigger.get("customEventFilter", []):
        vals = {p.get("key"): p.get("value") for p in f.get("parameter", [])}
        if f.get("type") == "EQUALS" and vals.get("arg0") == "{{_event}}":
            return vals.get("arg1")
    return None


def needs(tag: dict) -> list:
    """The consent types a tag waits for."""
    c = tag.get("consentSettings", {})
    status = c.get("consentStatus", "NOT_SET")
    if status == "NEEDED":
        return [x.get("value") for x in c.get("consentType", {}).get("list", [])]
    if status == "NOT_SET" and tag.get("type") in (GOOGLE_TAG, GA4_EVENT):
        return ["analytics_storage"]                       # Google tags check consent on their own
    return []


def defaults(cv: dict, region: str, gpc: bool = False) -> dict:
    """The consent state before the visitor answers. Without a default tag everything is granted."""
    state = {"analytics_storage": "granted", "ad_storage": "granted"}
    tag = next((t for t in cv.get("tag", []) if t.get("type") == CONSENT_DEFAULT and not t.get("paused")), None)
    if tag:
        rows = {r.get("region"): r for r in table(tag, "defaults")}
        row = rows.get(region) or rows.get("*") or {}
        state = {k: row.get(k, "denied") for k in state}
        if gpc and param(tag, "honourGpc") == "true":
            state["ad_storage"] = "denied"
    return state


def _value(template: str, model: dict, variables: dict):
    """'{{DLV - x}}' keeps the type of x; inside a longer text it becomes text."""
    whole = VAR.fullmatch(template or "")
    if whole and whole.group(1) in variables:
        return model.get(variables[whole.group(1)])
    return VAR.sub(lambda m: _text(model.get(variables[m.group(1)])) if m.group(1) in variables else m.group(), template or "")


def _text(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def run_page(cv: dict, page: dict, region: str = "EEA", gpc: bool = False) -> dict:
    """One page. Returns {hits, pixel, blocked, consent}: consent is the state at each push."""
    triggers = {t["triggerId"]: trigger_event(t) for t in cv.get("trigger", [])}
    triggers.update(BUILT_IN)
    variables = {v["name"]: param(v, "name") for v in cv.get("variable", []) if v.get("type") == "v"}
    tags = [t for t in cv.get("tag", []) if not t.get("paused") and t.get("type") in (GOOGLE_TAG, GA4_EVENT, HTML)]
    state, model, fired, pixel_on = defaults(cv, region, gpc), {}, set(), False
    hits, pixel, blocked, consent = [], [], [], []
    calls, times = page.get("calls", []), page.get("times", [])

    def send_calls(at):
        for c in calls:
            if c["at"] == at:
                row = {"event_name": c["event_name"], "event_id": c["event_id"], "params": c["params"], "consent": state["ad_storage"], "page": page["page"], "push": at - 1, "t": c.get("t", 0)}
                (pixel if pixel_on else blocked).append(row if pixel_on else {"event": c["event_name"], "vendor": "meta", "push": at - 1, "reason": "consent"})

    send_calls(0)
    for i, p in enumerate(page["dataLayer"]):
        ev = p.get("event")
        if isinstance(p.get("consent"), dict) and str(ev).startswith("consent_"):
            state = {**state, **p["consent"]}
        consent.append(dict(state))
        model.update({k: v for k, v in p.items() if k != "event"})
        for t in tags if ev else []:
            if ev not in [triggers.get(x) for x in t.get("firingTriggerId", [])]:
                continue
            if t.get("tagFiringOption") == "ONCE_PER_LOAD" and t["tagId"] in fired:
                continue
            name = "page_view" if t["type"] == GOOGLE_TAG else _value(param(t, "eventName"), {**model, "event": ev}, variables)
            if any(state.get(c) != "granted" for c in needs(t)):
                if t["type"] != HTML:
                    blocked.append({"event": name, "vendor": "ga4", "push": i, "reason": "consent", "tag": t["name"]})
                continue
            fired.add(t["tagId"])
            if t["type"] == HTML:
                pixel_on = pixel_on or "fbq" in (param(t, "html") or "")
                continue
            params = {"page_title": page.get("title", "")} if t["type"] == GOOGLE_TAG else {}
            if param(t, "sendEcommerceData") == "true":
                params.update({k: p[k] for k in ECOMMERCE if k in p})
            for row in table(t, "eventSettingsTable"):
                params[row.get("parameter")] = _value(row.get("parameterValue"), model, variables)
            hits.append({"en": name, "params": params, "consent": state["analytics_storage"], "page": page["page"], "push": i, "tag": t["name"]})
        send_calls(i + 1)
    for h in hits:
        h["t"] = times[h["push"]] if h["push"] < len(times) else 0
    return {"hits": hits, "pixel": pixel, "blocked": blocked, "consent": consent}


def simulate(container: dict, capture: dict) -> dict:
    """The same session with this container's tags. The site's own pushes and calls don't change."""
    cv = container["containerVersion"]
    steps = []
    for s in capture["steps"]:
        r = run_page(cv, s, capture.get("region", "EEA"), capture.get("gpc", False))
        steps.append({**s, "hits": r["hits"], "pixel": r["pixel"], "blocked": r["blocked"], "consent": r["consent"]})
    return {**capture, "steps": steps}


def received(capture: dict) -> dict:
    """The session as GA4 saw it: each hit becomes a push, so the plan rules run on what arrived."""
    return {**capture, "steps": [{**s, "pushed": s["dataLayer"], "dataLayer": [{**h["params"], "event": h["en"]} for h in s["hits"]]} for s in capture["steps"]]}


def _strings(o):
    if isinstance(o, str):
        yield o
    for v in o.values() if isinstance(o, dict) else o if isinstance(o, list) else ():
        yield from _strings(v)


def in_use(cv: dict) -> tuple:
    """(trigger IDs, variable names) something in the container needs: firing triggers, exceptions,
    triggers inside a trigger group, and variables read by tags, by those triggers or by each other."""
    ids = {i for t in cv.get("tag", []) for k in ("firingTriggerId", "blockingTriggerId") for i in t.get(k, [])}
    parts = [t for t in cv.get("trigger", []) if t.get("type") == "TRIGGER_GROUP" and t["triggerId"] in ids]
    ids |= {x.get("value") for t in parts for p in t.get("parameter", []) for x in p.get("list", []) if x.get("type") == "TRIGGER_REFERENCE"}
    todo = [cv.get("tag", []), [t for t in cv.get("trigger", []) if t["triggerId"] in ids], cv.get("zone", []), cv.get("transformation", [])]
    by_name, used = {v["name"]: v for v in cv.get("variable", [])}, set()
    while todo:
        for s in _strings(todo.pop()):
            for n in VAR.findall(s):
                if n in by_name and n not in used:
                    used.add(n)
                    todo.append(by_name[n].get("parameter", []))
    return ids, used


def unsupported(container: dict) -> list:
    """Parts of the container the replay leaves out."""
    cv, out = container["containerVersion"], []
    for t in cv.get("tag", []):
        if t.get("type") not in (GOOGLE_TAG, GA4_EVENT, HTML, CONSENT_DEFAULT):
            out.append(f"tag {t['name']} ({t.get('type')})")
        if t.get("blockingTriggerId"):
            out.append(f"exceptions on {t['name']}")
    for t in cv.get("trigger", []):
        if trigger_event(t) is None:
            out.append(f"trigger {t['name']} ({t.get('type')})")
        elif t.get("filter"):
            out.append(f"conditions on {t['name']}")
    return out
