"""The tracking plan as something a team edits: checked, compared, tried on the last recorded visit
before it counts, and drafted from a recording when there is none yet."""
from __future__ import annotations

import re

from .audit import KINDS, SNAKE, audit, is_pii

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
# GA4 sends these on its own, so nobody plans them
AUTOMATIC = {"scroll", "user_engagement", "session_start", "first_visit", "click", "file_download", "form_start", "form_submit", "video_start", "video_progress",
             "video_complete", "view_search_results"}
ITEM_KINDS = {k: v for k, v in KINDS.items() if k != "items"}
MAX_EVENTS, MAX_PARAMS, MAX_STEPS = 200, 50, 100


def clean(plan, base: dict) -> dict:
    """A plan that is safe to use, or ValueError with the first thing wrong. The patterns that find
    personal data come from base: a regular expression typed by a user could hang the audit."""
    if not isinstance(plan, dict) or not isinstance(plan.get("events"), dict):
        raise ValueError("a plan needs its events")
    if not 1 <= len(plan["events"]) <= MAX_EVENTS:
        raise ValueError(f"a plan has 1 to {MAX_EVENTS} events")
    events = {}
    for name, e in plan["events"].items():
        if not SNAKE.fullmatch(str(name)):
            raise ValueError(f"'{str(name)[:60]}' is not a GA4 event name: use lower case, digits and underscores, at most 40")
        if not isinstance(e, dict):
            raise ValueError(f"'{name}' needs steps and parameters")
        steps, params = e.get("steps"), e.get("params", {})
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS or not all(isinstance(s, str) and 0 < len(s) <= 200 for s in steps):
            raise ValueError(f"'{name}' needs the pages it is sent on")
        _params(name, params, KINDS)
        out = {"steps": list(dict.fromkeys(steps)), "params": dict(params)}
        if e.get("once_per") is not None:
            if not isinstance(e["once_per"], str) or e["once_per"] not in params:
                raise ValueError(f"'{name}' is once per '{e['once_per']}', which is not one of its parameters")
            out["once_per"] = e["once_per"]
        events[name] = out
    items = plan.get("items_required", base["items_required"])
    _params("items", items, ITEM_KINDS)
    currency = plan.get("currency", base["currency"])
    if not re.fullmatch(r"[A-Z]{3}", str(currency)):
        raise ValueError("the currency is a three-letter code")
    lists = {}
    for k in ("allowed_extra_params", "pii_param_names"):
        v = plan.get(k, base[k])
        if not isinstance(v, list) or len(v) > 200 or not all(isinstance(x, str) and NAME.fullmatch(x) for x in v):
            raise ValueError(f"{k} is a list of parameter names")
        lists[k] = sorted(set(v)) if k in plan and v != base[k] else list(v)
    return {"currency": currency, "items_required": dict(items), "events": events, **lists, "pii_patterns": base["pii_patterns"]}


def _params(name, params, kinds):
    if not isinstance(params, dict) or len(params) > MAX_PARAMS:
        raise ValueError(f"'{name}' has at most {MAX_PARAMS} parameters")
    for p, kind in params.items():
        if not NAME.fullmatch(str(p)):
            raise ValueError(f"'{str(p)[:60]}' is not a parameter name")
        if not isinstance(kind, str) or kind not in kinds:
            raise ValueError(f"'{name}'.{p} can be {', '.join(kinds)}")


def diff(a: dict, b: dict) -> list:
    """What changed, one line each."""
    A, B, out = a["events"], b["events"], []
    for n in B:
        if n not in A:
            out.append(f"{n} added")
            continue
        old, new = A[n], B[n]
        out += [f"{n}: {p} added" for p in new["params"] if p not in old["params"]]
        out += [f"{n}: {p} is now {KINDS[k]}" for p, k in new["params"].items() if p in old["params"] and old["params"][p] != k]
        out += [f"{n}: {p} removed" for p in old["params"] if p not in new["params"]]
        out += [f"{n}: expected on {s}" for s in new["steps"] if s not in old["steps"]]
        out += [f"{n}: no longer expected on {s}" for s in old["steps"] if s not in new["steps"]]
        if old.get("once_per") != new.get("once_per"):
            out.append(f"{n}: once per {new['once_per']}" if new.get("once_per") else f"{n}: may repeat")
    out += [f"{n} removed" for n in A if n not in B]
    for k, label in (("items_required", "items"), ("allowed_extra_params", "allowed extras"), ("pii_param_names", "personal data")):
        out += [f"{label}: {p} added" for p in b[k] if p not in a[k]] + [f"{label}: {p} removed" for p in a[k] if p not in b[k]]
    if a["currency"] != b["currency"]:
        out.append(f"currency: {b['currency']}")
    return out


def impact(old: dict, new: dict, capture: dict) -> dict:
    """The last recorded visit under both plans: what the new one would flag, and what it lets go."""
    key = lambda f: f"{f['rule']}:{f['step']}:{f['event']}:{f['title']}"  # noqa: E731
    brief = lambda f: {k: f[k] for k in ("severity", "step", "event", "title")}  # noqa: E731
    a, b = audit(capture, old), audit(capture, new)
    A, B = {key(f): f for f in a["findings"]}, {key(f): f for f in b["findings"]}
    return {"before": a["health"], "after": b["health"], "flags": [brief(f) for k, f in B.items() if k not in A], "clears": [brief(f) for k, f in A.items() if k not in B]}


def _kind(values: list):
    if all(isinstance(v, list) and v for v in values):
        return "items"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    if all(isinstance(v, str) and v for v in values):
        return "currency" if all(re.fullmatch(r"[A-Z]{3}", v) for v in values) else "string"
    return None


def page_pattern(step: str) -> str:
    """'/orders/FH-10482/thanks' -> '/orders/*/thanks': an address with a number in it is one of many."""
    return "/".join("*" if sum(c in "0123456789" for c in part) >= 3 else part for part in step.split("/"))


def learn(steps: list, base: dict) -> dict:
    """Draft a plan from what a visit sent. steps: [{step, events: [{event, ...params}]}].
    A parameter is required when every hit of the event had it with one type. The person who reviews
    the draft decides; nothing here says that what the site sends today is right."""
    seen: dict = {}
    for s in steps:
        for e in s["events"]:
            name = e.get("event")
            if isinstance(name, str) and SNAKE.fullmatch(name) and name not in AUTOMATIC:
                x = seen.setdefault(name, {"steps": [], "rows": []})
                page = page_pattern(s["step"])
                if page not in x["steps"]:
                    x["steps"].append(page)
                x["rows"].append({k: v for k, v in e.items() if k != "event"})
    events, extra, personal, item_rows = {}, set(), set(), []
    for name, x in list(seen.items())[:MAX_EVENTS]:
        params = {}
        for p in dict.fromkeys(k for r in x["rows"] for k in r):
            values = [r[p] for r in x["rows"] if p in r]
            if any(is_pii(p, v, base) for v in values):
                personal.add(p)
                continue
            if not NAME.fullmatch(p) or p in ("consent", "user_properties"):
                continue
            kind = _kind(values)
            if kind and len(values) == len(x["rows"]) and len(params) < MAX_PARAMS:
                params[p] = kind
            else:
                extra.add(p)
            if kind == "items":
                item_rows += [i for v in values for i in v if isinstance(i, dict)]
        events[name] = {"steps": x["steps"][:MAX_STEPS], "params": params}
        if "transaction_id" in params:
            events[name]["once_per"] = "transaction_id"
    items = {}
    for p in dict.fromkeys(k for r in item_rows for k in r):
        values = [r[p] for r in item_rows if p in r]
        kind = _kind(values)
        if NAME.fullmatch(p) and kind in ITEM_KINDS and len(values) == len(item_rows):
            items[p] = kind
    money = [r["currency"] for x in seen.values() for r in x["rows"] if isinstance(r.get("currency"), str) and re.fullmatch(r"[A-Z]{3}", r["currency"])]
    plan = {"currency": max(sorted(set(money)), key=money.count) if money else base["currency"], "items_required": items, "events": events,
            "allowed_extra_params": sorted(extra), "pii_param_names": list(base["pii_param_names"]), "pii_patterns": base["pii_patterns"]}
    return {"plan": plan, "left_out": sorted(personal), "hits": sum(len(x["rows"]) for x in seen.values())}


def from_recording(har: dict, base: dict) -> dict:
    from .har import read
    cap = read(har, base)
    out = learn([{"step": s["step"], "events": [{"event": h["en"], **h["params"]} for h in s["hits"]]} for s in cap["steps"]], base)
    if not out["plan"]["events"]:
        raise ValueError("There are no GA4 events in that recording.")
    return {"site": cap["site"], **out}
