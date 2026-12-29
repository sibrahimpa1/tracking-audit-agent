"""Check captured dataLayer pushes and GA4 hits against the tracking plan.

Every finding comes from a rule in code with the evidence that triggered it. The model only
explains findings in plain words (see explain.py); it never decides what is broken.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .simulate import _text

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


def on_step(name: str, steps: list) -> bool:
    """Whether an event is planned on a page. A plan made for page addresses can use * for one part."""
    parts = name.split("/")
    return any(s == name or ("*" in s and len(s.split("/")) == len(parts) and all(a in ("*", b) for a, b in zip(s.split("/"), parts))) for s in steps)


def _type_ok(value, kind: str, plan: dict) -> bool:
    if kind == "string":
        return isinstance(value, str) and value != ""
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "currency":
        return isinstance(value, str) and bool(CURRENCY.fullmatch(value))
    if kind == "items":
        return isinstance(value, list) and len(value) > 0
    return True


KINDS = {"string": "text", "number": "a number", "currency": "a three-letter currency code", "items": "a list with at least one item"}


def _kind(v) -> str:
    if v is None:
        return "empty"
    if isinstance(v, bool):
        return "true/false"
    return {str: "text" if v else "empty text", list: "a list" if v else "an empty list", dict: "an object"}.get(type(v), "a number")


def _events(step: dict) -> list:
    return [p for p in step["dataLayer"] if isinstance(p, dict) and isinstance(p.get("event"), str) and p["event"] and not p["event"].startswith(("consent_", "gtm."))]


def audit(capture: dict, plan: dict | None = None) -> dict:
    plan = plan or load_plan()
    found: list = []
    expected = plan["events"]
    seen_tx: dict = {}
    seen_hits: dict = {}

    def same(ev, tx):  # an ID can be anything a site puts there, a list included
        return json.dumps([ev, tx], sort_keys=True)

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
                elif not SNAKE.fullmatch(ev):
                    add("event_name_format", "medium", name, ev, f"'{ev}' is not a valid GA4 event name",
                        "GA4 event names are snake_case, start with a letter and have at most 40 characters.",
                        f"Rename '{ev}' to snake_case.", {"push": p})
        # 2. funnel coverage: planned events for this step that never fired
        for ev, spec in expected.items():
            if on_step(name, spec["steps"]) and ev not in fired:
                misnamed = any(f.rule == "misnamed_event" and f.step == name and f.title.endswith(f"'{ev}'") for f in found)
                if not misnamed:
                    add("missing_event", "high", name, ev, f"'{ev}' never {'reaches GA4' if 'pushed' in step else 'fires'} on the {name} step",
                        f"The tracking plan expects '{ev}' on the {name} step, but {'no tag sent it' if 'pushed' in step else 'the page pushed nothing with that name'}.",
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
                    add("wrong_type", "medium", name, ev, f"'{ev}'.{param} is {_kind(p[param])}, should be {KINDS[kind]}",
                        f"'{param}' is sent as {json.dumps(p[param], ensure_ascii=False, separators=(',', ':'))}. GA4 expects {KINDS[kind]}" + ("; it can't add up text." if kind == "number" else "."),
                        f"Send '{param}' as {KINDS[kind]} in the '{ev}' push.", {"push": p})
            for i, item in enumerate(p["items"] if isinstance(p.get("items"), list) else []):
                if not isinstance(item, dict):
                    continue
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
        # 4. duplicates: once-per events, by the pushes and by the hits that left for them
        for ev, spec in expected.items():
            key = spec.get("once_per")
            if key:
                for p in _events({"dataLayer": step.get("pushed", step["dataLayer"])}):
                    if p["event"] == ev and key in p:
                        seen_tx.setdefault(same(ev, p[key]), (ev, p[key], []))[2].append(name)
                ids = {same(ev, p[key]) for p in step.get("pushed", step["dataLayer"]) if p.get("event") == ev and key in p}
                sent = [h for h in step["hits"] if h["en"] == ev]
                if len(ids) == 1 and len(sent) > 1:
                    seen_hits.setdefault(next(iter(ids)), []).extend(sent)
        # 5. PII in any push, or in a hit that a tag filled from elsewhere
        flagged = set()
        for p in pushes + [{"event": h["en"], **(h.get("params") or {})} for h in step["hits"]]:
            for param, value in _flatten(p):
                if is_pii(param, value, plan) and (p["event"], param) not in flagged:
                    flagged.add((p["event"], param))
                    add("pii", "critical", name, p["event"], f"personal data in '{p['event']}'.{param}",
                        "GA4 terms forbid sending personal data. An email address in an event parameter is stored in GA4 and in any linked BigQuery export.",
                        f"Remove '{param}' from the '{p['event']}' push. If the email is needed, hash it server-side for user-provided data, never in event params.",
                        {"param": param, "value": mask(value)})
        # 6. consent: GA4 hits sent while analytics_storage was denied
        for h in step["hits"]:
            if h["consent"] != "granted":
                add("consent_leak", "critical", name, h["en"], f"'{h['en']}' sent before consent",
                    f"A GA4 hit for '{h['en']}' left the browser while analytics_storage was '{h['consent']}'. Under consent mode v2 this hit should wait or be cookieless.",
                    "Make the GA4 config tag wait for the consent update (consent initialization trigger, 'require additional consent: analytics_storage').",
                    {"hit": h})
    for k, (ev, raw, steps) in seen_tx.items():
        sent, tx = seen_hits.get(k, []), _text(raw)
        n = max(len(steps), len(sent))
        if n > 1:
            ids = sorted({_text((h.get("params") or {}).get(expected[ev]["once_per"])) for h in sent})
            tags = [h["tag"] for h in sent if h.get("tag")]
            renamed = len(ids) > 1
            add("duplicate_event", "critical", steps[0], ev, f"'{ev}' is sent {n} times for {tx}",
                f"GA4 receives {n} hits for the order '{tx}'" + (f" under different IDs ({', '.join(ids)}), so it can't tell they are one order" if renamed else "")
                + (f". Its revenue is counted {n} times." if renamed else f". GA4 can drop a web purchase that repeats an ID, but its exports and other tools may count it {n} times."),
                f"Send {ev} once: " + (f"pause '{tags[-1]}' in GTM." if len(set(tags)) > 1 else "remove the second listener, and guard on transaction_id (cookie or sessionStorage)."),
                {"transaction_id": raw, "count": n, **({"sent_as": ids} if ids else {}), **({"tags": tags} if tags else {})})
    found.sort(key=lambda f: (SEVERITY[f.severity], [s["step"] for s in capture["steps"]].index(f.step), f.rule))
    for i, f in enumerate(found, 1):
        f.id = f"F-{i:02d}"
    counts = {s: sum(f.severity == s for f in found) for s in SEVERITY}
    planned = sum(len([s for s in spec["steps"]]) for spec in expected.values())
    clean = planned - len({(f.step, f.event) for f in found if f.event in expected})
    score = health(counts)
    for f in found:  # evidence ends up in reports, tickets and the model prompt
        f.evidence = redact(f.evidence, plan)
        for k in ("title", "detail", "fix", "event"):
            setattr(f, k, redact(getattr(f, k), plan))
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


INTL_PHONE = re.compile(r"\+\d[\d\s().-]{6,}\d")
LOCAL_PHONE = re.compile(r"\(?\d[\d().-]*\s[\d\s().-]*\d")


def _phone(value: str) -> bool:
    """A phone number written as one. Bare digits are left alone: they are usually an ID or a time."""
    return bool(INTL_PHONE.search(value)) or bool(LOCAL_PHONE.fullmatch(value.strip()) and 8 <= sum(c.isdigit() for c in value) <= 15)


def is_pii(param: str, value, plan: dict) -> bool:
    if value is None or value == "" or isinstance(value, bool):
        return False
    if re.sub(r"\[\d+\]$", "", param).split(".")[-1].lower() in plan["pii_param_names"]:
        return True
    return isinstance(value, str) and (bool(re.search(plan["pii_patterns"]["email"], unquote(value))) or _phone(value))


def mask(value) -> str:
    value = unquote(str(value))
    m = re.match(r"^(.)[^@]*(@.)", value)
    return f"{m.group(1)}***{m.group(2)}***" if m else f"{value[:1]}***"


def redact(obj, plan: dict, key: str = ""):
    """A copy with every personal value masked."""
    if isinstance(obj, dict):
        return {k: redact(v, plan, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, plan, key) for v in obj]
    if is_pii(key, obj, plan):
        if isinstance(obj, str) and key.lower() not in plan["pii_param_names"] and not LOCAL_PHONE.fullmatch(obj.strip()):
            return INTL_PHONE.sub("+***", re.sub(plan["pii_patterns"]["email"], lambda m: mask(m.group()), unquote(obj)))
        return mask(obj)
    return obj
