"""GTM container check: read a container export (exportFormatVersion 2) and find the tag,
trigger and variable problems behind what the browser capture showed.

Rules, all in code:
- duplicate GA4 event tags: two GA4 event tags sending the same event name on triggers that
  match the same dataLayer event -> the event is sent twice;
- dead triggers: a custom-event trigger waiting for an event name the site never pushes
  (cross-checked against the capture) -> its tags never fire;
- planned events with no GA4 event tag at all;
- personal data mapped into event parameters (event settings table or variable names);
- non-Google tags (custom HTML, e.g. a Meta pixel) with no consent requirement: unlike Google
  tags, they have no built-in consent checks, so they need "additional consent" settings;
- triggers and variables nothing uses.
Each finding names the capture finding it explains, where there is one ("root cause").
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PII = {"email", "user_email", "phone", "first_name", "last_name", "address"}
GA4_EVENT, GOOGLE_TAG = "gaawe", "googtag"


def load(path: Path = ROOT / "recordings" / "gtm_container.json") -> dict:
    return json.loads(path.read_text())


def _param(tag: dict, key: str):
    return next((p.get("value") for p in tag.get("parameter", []) if p.get("key") == key), None)


def _settings(tag: dict) -> list:
    table = next((p for p in tag.get("parameter", []) if p.get("key") == "eventSettingsTable"), None)
    out = []
    for row in (table or {}).get("list", []):
        m = {x["key"]: x.get("value") for x in row.get("map", [])}
        out.append((m.get("parameter"), m.get("parameterValue")))
    return out


def _trigger_event(trigger: dict) -> str | None:
    if trigger.get("type") != "CUSTOM_EVENT":
        return None
    for f in trigger.get("customEventFilter", []):
        vals = {p["key"]: p.get("value") for p in f.get("parameter", [])}
        if vals.get("arg0") == "{{_event}}":
            return vals.get("arg1")
    return None


def check(container: dict, capture: dict, plan: dict) -> dict:
    cv = container["containerVersion"]
    tags, triggers, variables = cv.get("tag", []), cv.get("trigger", []), cv.get("variable", [])
    trig = {t["triggerId"]: t for t in triggers}
    pushed = {p["event"] for s in capture["steps"] for p in s["dataLayer"] if p.get("event")}
    findings = []

    def add(rule, severity, title, detail, fix, evidence, explains=None):
        findings.append({"rule": rule, "severity": severity, "title": title, "detail": detail, "fix": fix,
                         "evidence": evidence, "explains": explains or []})

    ga4 = [t for t in tags if t["type"] == GA4_EVENT]
    by_event: dict = {}
    for t in ga4:
        listened = {_trigger_event(trig[i]) for i in t.get("firingTriggerId", []) if i in trig}
        by_event.setdefault(_param(t, "eventName"), []).append((t, listened))
    # duplicates
    for ev, ts in by_event.items():
        if len(ts) > 1:
            shared = set.intersection(*[l for _, l in ts])
            if shared:
                names = [t["name"] for t, _ in ts]
                add("gtm_duplicate_tag", "critical", f"{len(ts)} GA4 tags send '{ev}' on the same trigger event",
                    f"Tags {', '.join(repr(n) for n in names)} all fire on the '{', '.join(sorted(shared))}' dataLayer event, so GA4 receives '{ev}' {len(ts)} times.",
                    f"Pause or delete {names[-1]!r}; keep one GA4 event tag per event.", {"tags": names}, [f"duplicate_event:{ev}"])
    # dead triggers
    for t in triggers:
        ev = _trigger_event(t)
        users = [x["name"] for x in tags if t["triggerId"] in x.get("firingTriggerId", [])]
        if ev and users and ev not in pushed:
            near = next((p for p in pushed if p.replace("_", "").lower() == ev.replace("_", "").lower()), None)
            add("gtm_dead_trigger", "high", f"trigger {t['name']!r} waits for '{ev}', which the site never pushes",
                f"The site pushes {near!r} instead, so {', '.join(repr(u) for u in users)} never fires." if near else
                f"No page in the funnel pushes '{ev}', so {', '.join(repr(u) for u in users)} never fires.",
                f"Change the site to push '{ev}' (preferred, GA4 name) or the trigger to listen for {near!r}." if near else f"Push '{ev}' from the site or remove the tag.",
                {"trigger": t["name"], "listens_for": ev, "site_pushes": near}, [f"misnamed_event:{near}"] if near else [])
    # planned events without any GA4 tag
    for ev in plan["events"]:
        if ev != "page_view" and ev not in by_event:
            add("gtm_missing_tag", "high", f"no GA4 event tag for '{ev}'",
                f"The container has no GA4 event tag that sends '{ev}', so even a correct dataLayer push would not reach GA4.",
                f"Add a GA4 event tag 'GA4 - {ev}' on a custom-event trigger for '{ev}', with ecommerce data on.",
                {"planned_event": ev}, [f"missing_event:{ev}"])
    # PII in parameters
    for t in ga4:
        for param, value in _settings(t):
            var = (value or "").strip("{} ").lower()
            if (param or "").lower() in PII or any(p in var for p in PII):
                add("gtm_pii_param", "critical", f"{t['name']!r} maps personal data into '{param}'",
                    f"The tag sends '{param}' = {value}, which puts customer data into GA4.",
                    f"Delete the '{param}' row from {t['name']!r} and the variable behind it.",
                    {"tag": t["name"], "parameter": param, "value": value}, [f"pii:{_param(t, 'eventName')}"])
    # consent on non-Google tags
    for t in tags:
        if t["type"] not in (GA4_EVENT, GOOGLE_TAG) and t.get("consentSettings", {}).get("consentStatus") != "NEEDED":
            add("gtm_consent_setting", "high", f"{t['name']!r} has no consent requirement",
                "Google tags adjust to consent mode on their own; custom HTML tags such as a Meta pixel do not. This one fires on every page whatever the visitor chose.",
                f"In {t['name']!r} > Advanced > Consent settings, require additional consent for ad_storage.",
                {"tag": t["name"], "type": t["type"], "consentStatus": t.get("consentSettings", {}).get("consentStatus")})
    # unused triggers and variables
    used_triggers = {i for t in tags for i in t.get("firingTriggerId", [])}
    for t in triggers:
        if t["triggerId"] not in used_triggers:
            add("gtm_unused", "low", f"trigger {t['name']!r} is not used by any tag", "Unused triggers make the container harder to reason about.",
                "Delete it.", {"trigger": t["name"]})
    text = json.dumps(tags)
    for v in variables:
        if "{{" + v["name"] + "}}" not in text:
            add("gtm_unused", "low", f"variable {v['name']!r} is not used by any tag", "Unused variables make the container harder to reason about.",
                "Delete it.", {"variable": v["name"]})
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: order[f["severity"]])
    for i, f in enumerate(findings, 1):
        f["id"] = f"G-{i:02d}"
    summary = {"tags": len(tags), "ga4_event_tags": len(ga4), "triggers": len(triggers), "variables": len(variables),
               "container": cv.get("container", {}).get("name", "")}
    return {"findings": findings, "summary": summary,
            "tags": [{"name": t["name"], "type": t["type"], "event": _param(t, "eventName"),
                      "triggers": [trig[i]["name"] if i in trig else "All Pages" for i in t.get("firingTriggerId", [])],
                      "consent": t.get("consentSettings", {}).get("consentStatus")} for t in tags]}


def link_root_causes(audit_findings: list, gtm: dict) -> None:
    """Attach GTM root causes to browser findings ('duplicate_event:purchase' etc.)."""
    for f in audit_findings:
        key = f"{f['rule']}:{f['event']}"
        f["root_causes"] = [g["id"] for g in gtm["findings"] if key in g["explains"]]
