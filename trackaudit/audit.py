"""Check captured dataLayer pushes and GA4 hits against the tracking plan.

Every finding comes from a rule in code with the evidence that triggered it. The model only
explains findings in plain words (see explain.py); it never decides what is broken.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEVERITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SNAKE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
RESERVED = {"ecommerce", "gtm.uniqueEventId"}


@dataclass
class Finding:
    rule: str
    severity: str
    step: str
    event: str
    title: str
    detail: str
    fix: str
    evidence: dict = field(default_factory=dict)
    id: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def load_plan(path: Path = ROOT / "tracking_plan.json") -> dict:
    return json.loads(path.read_text())


def _type_ok(value, kind: str, plan: dict) -> bool:
    if kind == "string":
        return isinstance(value, str) and value != ""
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "currency":
        return isinstance(value, str) and bool(CURRENCY.match(value))
    if kind == "items":
        return isinstance(value, list) and len(value) > 0
    return True


def _events(step: dict) -> list:
    return [p for p in step["dataLayer"] if p.get("event") and not str(p["event"]).startswith("consent_")]


def audit(capture: dict, plan: dict | None = None) -> dict:
    plan = plan or load_plan()
    found: list = []
    expected = plan["events"]
    seen_tx: dict = {}

    def add(*a, **k):
        found.append(Finding(*a, **k))

    for step in capture["steps"]:
        name = step["step"]
        pushes = _events(step)
        fired = [p["event"] for p in pushes]
        # 1. naming: events that are not snake_case GA4 names, and near-misses of planned events
        for p in pushes:
            ev = p["event"]
            if ev not in expected:
                near = next((e for e in expected if e.replace("_", "") == re.sub(r"[^a-z]", "", ev.lower())), None)
                if near:
                    add("misnamed_event", "high", name, ev, f"'{ev}' should be '{near}'",
                        f"The page pushes '{ev}'. GA4 only recognises '{near}', so this step is missing from ecommerce reports.",
                        f"Rename the dataLayer event '{ev}' to '{near}' and update the GTM trigger that listens for it.",
                        {"push": p})
                elif not SNAKE.match(ev):
                    add("event_name_format", "medium", name, ev, f"'{ev}' is not a valid GA4 event name",
                        "GA4 event names are snake_case, start with a letter and have at most 40 characters.",
                        f"Rename '{ev}' to snake_case.", {"push": p})
        # 2. funnel coverage: planned events for this step that never fired
        for ev, spec in expected.items():
            if name in spec["steps"] and ev not in fired:
                misnamed = any(f.rule == "misnamed_event" and f.step == name and f.title.endswith(f"'{ev}'") for f in found)
                if not misnamed:
                    add("missing_event", "high", name, ev, f"'{ev}' never fires on the {name} step",
                        f"The tracking plan expects '{ev}' on the {name} step, but the page pushed nothing with that name.",
                        f"Add a GTM tag (or a dataLayer push in the site code) that sends '{ev}' with {', '.join(spec['params'])}.",
                        {"fired_on_step": fired})
        # 3. parameters: required params present and typed; items complete; no unplanned params
        for p in pushes:
            ev = p["event"]
            spec = expected.get(ev)
            if not spec:
                continue
            for param, kind in spec["params"].items():
                if param not in p:
                    add("missing_param", "high" if param in ("currency", "value", "transaction_id") else "medium",
                        name, ev, f"'{ev}' has no '{param}'",
                        f"'{param}' is required for '{ev}'. Without it GA4 drops revenue or cannot build the report.",
                        f"Add '{param}' to the '{ev}' push (data layer variable in GTM).", {"push": p})
                elif not _type_ok(p[param], kind, plan):
                    add("wrong_type", "medium", name, ev, f"'{ev}'.{param} is {type(p[param]).__name__}, should be {kind}",
                        f"'{param}' is sent as {json.dumps(p[param])}. GA4 expects a {kind}; strings in numeric fields break revenue sums.",
                        f"Send '{param}' as a {kind} (no quotes) in the '{ev}' push.", {"push": p})
            for i, item in enumerate(p.get("items") or []):
                for key, kind in plan["items_required"].items():
                    if key not in item:
                        add("item_incomplete", "medium", name, ev, f"item {i + 1} in '{ev}' has no '{key}'",
                            f"Item '{item.get('item_name', i + 1)}' is missing '{key}', so it cannot be joined to product data.",
                            f"Fill '{key}' for every item in the '{ev}' items array.", {"item": item})
            allowed = set(spec["params"]) | set(plan["allowed_extra_params"]) | {"event"} | RESERVED
            for param in p:
                if param in plan["pii_param_names"]:
                    continue
                if param not in allowed:
                    add("unplanned_param", "low", name, ev, f"'{ev}' sends unplanned '{param}'",
                        f"'{param}' is not in the tracking plan.", f"Remove '{param}' or add it to the plan.", {"push": p})
            # 4. duplicates: once-per keys
            key = spec.get("once_per")
            if key and key in p:
                seen_tx.setdefault((ev, p[key]), []).append(p)
        # 5. PII in any push
        for p in pushes:
            for param, value in _flatten(p):
                pii = param.split(".")[-1] in plan["pii_param_names"] or any(
                    re.search(rx, str(value)) for k, rx in plan["pii_patterns"].items() if k == "email")
                if pii and isinstance(value, str):
                    add("pii", "critical", name, p["event"], f"personal data in '{p['event']}'.{param}",
                        "GA4 terms forbid sending personal data. An email address in an event parameter is stored in GA4 and in any linked BigQuery export.",
                        f"Remove '{param}' from the '{p['event']}' push. If the email is needed, hash it server-side for user-provided data, never in event params.",
                        {"param": param, "value": _mask(value)})
        # 6. consent: GA4 hits sent while analytics_storage was denied
        for h in step["hits"]:
            if h["consent"] != "granted":
                add("consent_leak", "critical", name, h["en"], f"'{h['en']}' sent before consent",
                    f"A GA4 hit for '{h['en']}' left the browser while analytics_storage was '{h['consent']}'. Under consent mode v2 this hit should wait or be cookieless.",
                    "Make the GA4 config tag wait for the consent update (consent initialization trigger, 'require additional consent: analytics_storage').",
                    {"hit": h})
    for (ev, tx), pushes in seen_tx.items():
        if len(pushes) > 1:
            add("duplicate_event", "critical", "purchase", ev, f"'{ev}' fires {len(pushes)} times for {tx}",
                f"The same transaction_id '{tx}' is pushed {len(pushes)} times, so revenue for this order is counted {len(pushes)} times.",
                "Fire purchase once: remove the second listener, and add a guard (cookie or sessionStorage flag on transaction_id).",
                {"transaction_id": tx, "count": len(pushes)})
    found.sort(key=lambda f: (SEVERITY[f.severity], [s["step"] for s in capture["steps"]].index(f.step), f.rule))
    for i, f in enumerate(found, 1):
        f.id = f"F-{i:02d}"
    counts = {s: sum(f.severity == s for f in found) for s in SEVERITY}
    planned = sum(len([s for s in spec["steps"]]) for spec in expected.values())
    clean = planned - len({(f.step, f.event) for f in found if f.event in expected})
    score = health(counts)
    return {"findings": [f.to_dict() for f in found], "counts": counts, "health": score,
            "events_checked": planned, "events_clean": max(0, clean)}


PENALTY = {"critical": 15, "high": 8, "medium": 4, "low": 1}


def health(counts: dict) -> int:
    """100 for a clean funnel; each finding costs its severity weight, with diminishing
    returns so a badly broken setup still compares with a merely broken one."""
    import math
    return round(100 * math.exp(-sum(PENALTY[s] * n for s, n in counts.items()) / 100))


def _flatten(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _flatten(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _flatten(v, f"{prefix}[{i}]")
    else:
        yield prefix, obj


def _mask(value: str) -> str:
    return re.sub(r"(^.).*(@.).*", r"\1***\2***", value)
