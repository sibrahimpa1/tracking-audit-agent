"""Audit a recording from any site, made with the browser's own developer tools.

DevTools > Network > Export HAR saves every request a visit made. `read` keeps the GA4 and Meta
ones and puts them back on the page they came from; `check` runs the plan rules on what was sent
and adds what only real traffic shows: consent signals, tags that send twice, blocked requests, and
GA4 and Meta disagreeing about the same order. web/har.js is the same code for the page, where the
file never leaves the browser; tests/test_har.py keeps the two identical.
"""
from __future__ import annotations

import calendar
import datetime
import json
import math
import re
from urllib.parse import parse_qsl, unquote

from .audit import SEVERITY, audit, health, is_pii, load_plan, mask, redact
from .sitewalk import consent_from_gcs, meta_fields, parse_ga4

MAX_EVENTS = 2000
URL = re.compile(r"(https?)://([^/?#]*)([^?#]*)(?:\?([^#]*))?", re.I)
TIME = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:?\d\d)?", re.A)
HASHED = re.compile(r"[0-9a-f]{64}", re.I)
STANDARD = {"AddPaymentInfo", "AddToCart", "AddToWishlist", "CompleteRegistration", "InitiateCheckout", "Lead", "Purchase", "Search", "StartTrial", "Subscribe", "ViewContent"}


class NotHar(ValueError):
    pass


def _url(text) -> tuple:
    """(host, path, query) of a web address, or None."""
    m = URL.match(text) if isinstance(text, str) else None
    if not m:
        return None
    host = m.group(2).rsplit("@", 1)[-1].split(":")[0].lower()
    return host, m.group(3) or "/", m.group(4) or ""


def _time(text):
    """Milliseconds since 1970, or None."""
    m = TIME.fullmatch(text) if isinstance(text, str) else None
    if not m:
        return None
    try:
        t = datetime.datetime(*map(int, m.groups()[:6]))
    except ValueError:
        return None
    ms, zone = calendar.timegm(t.timetuple()) * 1000 + int(((m.group(7) or "") + "000")[:3]), m.group(8)
    if zone and zone != "Z":
        digits = zone[1:].replace(":", "")
        ms -= (1 if zone[0] == "+" else -1) * (int(digits[:2]) * 60 + int(digits[2:])) * 60000
    return ms


def _body(request: dict) -> str:
    post = request.get("postData")
    if not isinstance(post, dict):
        return ""
    if isinstance(post.get("text"), str) and post["text"]:
        return post["text"]
    rows = post.get("params") if isinstance(post.get("params"), list) else []
    return "&".join(f"{p['name']}={p['value']}" for p in rows if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("value"), str))


def read(har: dict, plan: dict | None = None) -> dict:
    """A HAR as a capture: one step per page address, with the hits and pixel events it sent."""
    plan = plan or load_plan()
    entries = (har.get("log") or {}).get("entries") if isinstance(har, dict) and isinstance(har.get("log"), dict) else None
    if not isinstance(entries, list):
        raise NotHar("That is not a HAR file.")
    found, site = [], None
    for e in entries:
        request = e.get("request") if isinstance(e, dict) else None
        url = _url(request.get("url")) if isinstance(request, dict) else None
        if not url:
            continue
        host, path, query = url
        ga4, meta = path.endswith("/g/collect"), bool(re.search(r"(^|\.)facebook\.com$", host)) and path.rstrip("/") == "/tr"
        if not (ga4 or meta):
            continue
        address, body = f"https://x{path}?{query}", _body(request)
        response = e.get("response") if isinstance(e.get("response"), dict) else {}
        blocked = "ERR_BLOCKED" in str(response.get("_error") or "")
        at = _time(e.get("startedDateTime"))
        if ga4:
            lines = [dict(parse_qsl(line)) for line in re.split(r"\r\n|\r|\n", body) if line.strip()] or [{}]
            shared = dict(parse_qsl(query))
            fields = [f for f in ({**shared, **line} for line in lines) if "en" in f]
            for f, h in zip(fields, parse_ga4(address, body)):
                gcs = f.get("gcs", "")
                h["params"].update({"page_title": f["dt"]} if h["en"] == "page_view" and "dt" in f else {})
                lists = [i.get("item_list_name") for i in h["params"].get("items", [])]
                if lists and all(lists) and "item_list_name" not in h["params"]:
                    h["params"]["item_list_name"] = lists[0]
                user = {k[3:]: v for k, v in f.items() if k.startswith("up.")}
                if "uid" in f:
                    user["user_id"] = f["uid"]
                if user:
                    h["params"]["user_properties"] = user
                ads = "unknown" if consent_from_gcs(gcs) == "unknown" else "granted" if gcs[2] == "1" else "denied"
                found.append({"vendor": "ga4", "at": at, "dl": f.get("dl"), "title": f.get("dt", ""), "blocked": blocked, "row": {**h, "ads": ads}})
        else:
            q = meta_fields(address, body)
            if "ev" in q:
                params = {k[3:-1]: v for k, v in q.items() if re.fullmatch(r"cd\[.+\]", k)}
                user = {k[3:-1]: v for k, v in q.items() if re.fullmatch(r"ud\[.+\]", k) and not HASHED.fullmatch(v)}
                if user:
                    params["user_data"] = user
                found.append({"vendor": "meta", "at": at, "dl": q.get("dl"), "title": "", "blocked": blocked, "row": {"event_name": q["ev"], "event_id": q.get("eid"), "params": params, "consent": "unknown", "id": q.get("id")}})
        if len(found) > MAX_EVENTS:
            raise NotHar(f"That recording has more than {MAX_EVENTS} events. Record a shorter visit.")
    if not found:
        raise NotHar("There are no GA4 or Meta requests in that file.")
    last = next((f["at"] for f in found if f["at"] is not None), 0)
    for f in found:  # a request without a time stays next to the one before it
        last = f["at"] = last if f["at"] is None else f["at"]
    found.sort(key=lambda f: f["at"])
    steps: dict = {}
    for f in found:
        page = _url(f["dl"])
        name = redact(unquote(page[1]), plan) if page else "Unknown page"
        site = site or (page and page[0])
        s = steps.setdefault(name, {"step": name, "page": page[0] if page else "", "title": "", "dataLayer": [], "hits": [], "pixel": [], "blocked": [], "start": f["at"], "end": 0, "query": {}})
        s["title"] = s["title"] or f["title"]
        if page:
            s["query"].update(dict(parse_qsl(page[2])))
        s["end"] = f["at"] - s["start"]
        row = {**f["row"], "t": f["at"] - s["start"]}
        if f["blocked"]:
            s["blocked"].append({"event": row.get("en") or row["event_name"], "vendor": f["vendor"], "t": row["t"], "reason": "blocked"})
        else:
            s["hits" if f["vendor"] == "ga4" else "pixel"].append(row)
    first = found[0]["at"]
    return {"site": site or "Unknown site", "at": first, "steps": [{**s, "start": s["start"] - first} for s in steps.values()]}


def _cents(v):
    try:
        n = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) or re.fullmatch(r"-?[0-9]{1,12}(\.[0-9]+)?", v) else None
    except TypeError:
        return None
    return None if n is None else math.floor(n * 100 + .5)


def _flat(o, prefix=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _flat(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _flat(v, f"{prefix}[{i}]")
    else:
        yield prefix, o


def check(cap: dict, plan: dict | None = None) -> dict:
    """The plan rules on every GA4 property the site sends to, then the rules for real traffic."""
    plan = plan or load_plan()
    out: dict = {}
    order = [s["step"] for s in cap["steps"]]

    def add(rule, severity, step, event, title, detail, fix, evidence=None):
        event = redact(event, plan)
        f = {"rule": rule, "severity": severity, "step": step, "event": event, **{k: redact(v, plan) for k, v in (("title", title), ("detail", detail), ("fix", fix), ("evidence", evidence or {}))}}
        out.setdefault((rule, step, event, f["title"]), f)

    # the plan rules, once per property: the same purchase in two properties is not a duplicate
    properties = list(dict.fromkeys(h["tid"] or "" for s in cap["steps"] for h in s["hits"])) or [""]
    reports = []
    for tid in properties:
        steps = []
        for s in cap["steps"]:
            mine = [h for h in s["hits"] if (h["tid"] or "") == tid]
            rows = [{**h["params"], "event": h["en"]} for h in mine]
            steps.append({"step": s["step"], "dataLayer": rows, "pushed": rows, "hits": [{"en": h["en"], "params": h["params"], "consent": "granted"} for h in mine]})
        reports.append(audit({"steps": steps}, plan)["findings"])
    missing = [{(f["step"], f["event"]) for f in r if f["rule"] == "missing_event"} for r in reports]
    for f in (f for r in reports for f in r):
        if f["rule"] == "unplanned_param" or (f["rule"] == "missing_event" and not all((f["step"], f["event"]) in m for m in missing)):
            continue  # someone else's site: parameters outside this plan are theirs to choose
        out.setdefault((f["rule"], f["step"], f["event"], f["title"]), {k: v for k, v in f.items() if k != "id"})

    flow = sorted(((s["start"] + r["t"], v, s["step"], r) for s in cap["steps"] for v, rows in (("ga4", s["hits"]), ("meta", s["pixel"])) for r in rows), key=lambda x: x[0])
    ga4, meta = [x for x in flow if x[1] == "ga4"], [x for x in flow if x[1] == "meta"]
    # personal data in page addresses and in what Meta receives
    for s in cap["steps"]:
        for k, v in s["query"].items():
            if is_pii(k, v, plan) and (s["hits"] or s["pixel"]):
                event = (s["hits"][0]["en"] if s["hits"] else s["pixel"][0]["event_name"])
                add("pii", "critical", s["step"], event, f"personal data in the address of {s['step']}", "Every tag sends the page address along, so whatever is in it reaches GA4 and Meta.",
                    f"Take '{k}' out of the address, or remove it before the tags read page_location.", {"param": k, "value": mask(v)})
    for _, _, step, r in meta:
        for k, v in _flat(r["params"]):
            if is_pii(k, v, plan):
                add("pii", "critical", step, r["event_name"], f"personal data in Meta '{r['event_name']}'.{k}", "Meta accepts contact details only in hashed form, and never in event parameters.",
                    f"Remove '{k}' from the {r['event_name']} event.", {"param": k, "value": mask(v)})
    # consent
    if ga4 and all(r["consent"] == "unknown" for _, _, _, r in ga4):
        _, _, step, r = ga4[0]
        add("consent_signal", "high", step, r["en"], "GA4 hits carry no consent state", "None of the hits say whether the visitor agreed. Google needs that signal for visitors in the EEA and the UK.",
            "Turn on consent mode: set defaults before the tags load, then update them when the visitor answers.")
    known = [(at, r["ads"]) for at, _, _, r in ga4 if r["ads"] != "unknown"]
    for at, _, step, r in meta:
        before, after = [a for t, a in known if t <= at], [a for t, a in known if t > at]
        if before and after and before[-1] == after[0] == "denied":  # refused before and still refused after
            add("meta_consent", "critical", step, r["event_name"], f"Meta {r['event_name']} sent while ad consent was denied", f"GA4 reported ad_storage as denied just before and just after the pixel sent {r['event_name']}.",
                "Make the Meta base tag wait for ad_storage.")
    # the same hit twice within a second
    seen: dict = {}
    for at, _, step, r in ga4:
        if (plan["events"].get(r["en"]) or {}).get("once_per"):
            continue
        same = (step, r["en"], r["tid"], json.dumps(r["params"], sort_keys=True))
        if same in seen and at - seen[same] < 1000:
            add("repeat_hit", "high", step, r["en"], f"'{r['en']}' is sent twice within a second", f"Two identical hits went to {r['tid'] or 'the same property'}, so GA4 counts the event twice.",
                "Look for a second Google tag on the page, or a trigger that fires twice.", {"params": r["params"]})
        seen[same] = at
    for _, _, step, r in meta:
        if r["event_name"] in STANDARD and not r["event_id"]:
            add("meta_event_id", "high" if r["event_name"] == "Purchase" else "medium", step, r["event_name"], f"Meta {r['event_name']} has no event ID", "If your server sends this event too, Meta can't tell that both are the same and counts two.",
                f"Pass the same eventID from the browser and the server with {r['event_name']}.", {"pixel": r["id"]})
    # one order, two values
    sales, pixel = {json.dumps([r["params"].get(k) for k in ("transaction_id", "value", "currency")]): (step, r) for _, _, step, r in ga4 if r["en"] == "purchase"}, [r for _, _, _, r in meta if r["event_name"] == "Purchase"]
    if len(sales) == 1 and len(pixel) == 1:
        step, r = next(iter(sales.values()))
        a, b, ca, cb = _cents(r["params"].get("value")), _cents(pixel[0]["params"].get("value")), r["params"].get("currency"), pixel[0]["params"].get("currency")
        if a is not None and b is not None and a != b and (ca is None or cb is None or ca == cb):
            money = lambda c: f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"  # noqa: E731
            add("value_mismatch", "high", step, "purchase", f"GA4 got {money(a)} for the order, Meta got {money(b)}", "The two tools will report different revenue for the same purchase.",
                "Read both values from the same data layer variable, with the same rule for tax and shipping.", {"ga4": r["params"].get("value"), "meta": pixel[0]["params"].get("value")})
    for s in cap["steps"]:
        for b in s["blocked"]:
            add("blocked", "low", s["step"], b["event"], f"'{b['event']}' was blocked in this browser", "An ad blocker or a browser setting stopped the request, so this visit is not complete.", "Record again with blockers off.")
    findings = sorted(out.values(), key=lambda f: (SEVERITY[f["severity"]], order.index(f["step"]), f["rule"]))
    counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITY}
    return {"findings": [{"id": f"F-{i:02d}", **f} for i, f in enumerate(findings, 1)], "counts": counts, "health": health(counts)}


def audit_har(har: dict, plan: dict | None = None) -> dict:
    """What the API and the command line return: the findings and the visit, with personal data masked."""
    plan = plan or load_plan()
    cap = read(har, plan)
    rep = check(cap, plan)
    steps = [{"step": s["step"], "ga4": [redact({"event": h["en"], **h["params"]}, plan) for h in s["hits"]], "meta": [redact({"event": x["event_name"], "event_id": x["event_id"], **x["params"]}, plan) for x in s["pixel"]],
              "blocked": [redact(b["event"], plan) for b in s["blocked"]]} for s in cap["steps"]]
    return {"site": cap["site"], **rep, "steps": steps}
