"""Audit any site: walk a funnel described in a JSON config with Playwright and capture
dataLayer pushes, real GA4 hits (/g/collect) and Meta pixel requests (facebook.com/tr).

Config (see funnels/example.json):
{
  "name": "My shop",
  "consent": {"accept": "#accept-cookies", "reject": "#reject-cookies"},   optional: the banner's buttons
  "steps": [
    {"step": "home", "url": "https://shop.example/"},
    {"step": "product", "url": "https://shop.example/p/1", "actions": [{"click": "button.add-to-cart"}, {"wait": 800}]},
    ...
  ]
}
Step names should match the tracking plan (home, product, cart, checkout, purchase).
Needs `pip install playwright` and a Chromium (`playwright install chromium`, or CHROME=/path).
"""
from __future__ import annotations

import datetime
import json
import math
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

GA4_PATH = re.compile(r"/g/collect$")
NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?")
FORM_PART = re.compile(r'form-data; name="([^"]+)"\r?\n\r?\n(.*?)\r?\n--', re.S)
ITEM_KEYS = {"id": "item_id", "nm": "item_name", "br": "item_brand", "ca": "item_category", "c2": "item_category2", "c3": "item_category3", "c4": "item_category4", "c5": "item_category5",
             "va": "item_variant", "pr": "price", "qt": "quantity", "cp": "coupon", "ds": "discount", "ln": "item_list_name", "li": "item_list_id", "lp": "index", "lo": "location_id", "af": "affiliation"}


def _is_meta(url: str) -> bool:
    u = urlsplit(url)
    return bool(re.search(r"(^|\.)facebook\.com$", u.hostname or "")) and u.path.rstrip("/") == "/tr"


def _number(v: str):
    """epn.* values are numbers, but the page sends them, so anything can be in there."""
    if not NUMBER.fullmatch(v) or math.isinf(float(v)):
        return v
    n = float(v)
    return int(n) if n.is_integer() and abs(n) < 2**53 else n


def _item(text: str) -> dict:
    """One prN field: two-letter keys joined by '~', own parameters as k0<name>~v0<value>."""
    out, names = {}, {}
    for part in text.replace("~~", "\0").split("~"):
        key, value = part[:2], part[2:].replace("\0", "~")
        if key in ITEM_KEYS:
            out[ITEM_KEYS[key]] = _number(value) if ITEM_KEYS[key] in ("price", "quantity", "discount", "index") else value
        elif re.fullmatch(r"k\d", key):
            names[key[1]] = value
        elif re.fullmatch(r"v\d", key) and key[1] in names:
            out[names[key[1]]] = value
    return out


def normalise(pushes: list) -> list:
    """dataLayer also holds gtag() calls ({"0": "event", "1": name, "2": params}) and, on some sites,
    plain functions or arrays. Keep what the rules can read, as pushes."""
    out = []
    for p in pushes or []:
        if not isinstance(p, dict):
            continue
        cmd, name, params = p.get("0"), p.get("1"), p.get("2")
        if cmd == "event" and isinstance(name, str):
            out.append({**(params if isinstance(params, dict) else {}), "event": name})
        elif cmd == "consent" and isinstance(params, dict):
            out.append({"event": f"consent_{name}", "consent": params})
        elif "0" not in p:
            out.append(p)
    return out


def check_config(config: dict) -> None:
    """Fail before the browser starts: only web pages, never file:// or chrome:// addresses."""
    if not config.get("steps"):
        raise ValueError("the funnel config has no steps")
    for s in config["steps"]:
        u = urlsplit(s.get("url", ""))
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError(f"step {s.get('step')!r}: {s.get('url')!r} is not an http(s) address")


def consent_from_gcs(gcs: str | None) -> str:
    """GA4's gcs parameter is G1 + ad_storage + analytics_storage flags, e.g. G111 / G100 / G101."""
    if not gcs or len(gcs) < 4:
        return "unknown"
    return "granted" if gcs[3] == "1" else "denied"


def parse_ga4(url: str, body: str = "") -> list:
    """One request can carry several hits: the query string holds shared fields, each body line one hit."""
    shared = dict(parse_qsl(urlsplit(url).query))
    lines = [l for l in re.split(r"\r\n|\r|\n", body or "") if l.strip()] or [""]
    hits = []
    for line in lines:
        fields = {**shared, **dict(parse_qsl(line))}
        if "en" not in fields:
            continue
        params, items = {}, []
        for k, v in fields.items():
            if k.startswith("ep."):
                params[k[3:]] = v
            elif k.startswith("epn."):
                params[k[4:]] = _number(v)
            elif re.fullmatch(r"pr[0-9]{1,3}", k):
                items.append((int(k[2:]), _item(v)))
        if "cu" in fields:
            params["currency"] = fields["cu"]
        if items:
            params["items"] = [item for _, item in sorted(items, key=lambda x: x[0])]
        hits.append({"en": fields["en"], "params": params, "consent": consent_from_gcs(fields.get("gcs")),
                     "tid": fields.get("tid")})
    return hits


def meta_fields(url: str, body: str = "") -> dict:
    """The pixel sends short events in the address and long ones as a form."""
    form = dict(FORM_PART.findall(body)) if "form-data; name=" in (body or "") else dict(parse_qsl(body or ""))
    return {**dict(parse_qsl(urlsplit(url).query)), **form}


def parse_meta(url: str, body: str = "") -> dict | None:
    q = meta_fields(url, body)
    if "ev" not in q or q["ev"] == "PageView":
        return None
    return {"event_name": q["ev"], "event_id": q.get("eid"), "params": {k[3:-1]: v for k, v in q.items() if k.startswith("cd[")},
            "consent": "unknown"}


def as_traffic(cap: dict, choice: str = "accept", region: str = "EEA") -> dict:
    """The walk as a recording of real requests, under the plan's step names. Shops that only note
    their hits in the page, like the demo shop, stay as they are."""
    from .har import NotHar, read
    if not any(s.get("requests") for s in cap["steps"]):
        return {**cap, "region": region, "choice": choice, "gpc": False, "steps": [{k: v for k, v in s.items() if k != "requests"} for s in cap["steps"]]}
    out, clock = [], 0
    for s in cap["steps"]:
        step = {"step": s["step"], "page": s["page"], "title": s.get("title", ""), "dataLayer": s["dataLayer"], "hits": [], "pixel": [], "blocked": [], "query": {}, "start": clock, "end": 0}
        try:
            parts = read({"log": {"entries": s.get("requests", [])}})["steps"]
        except NotHar:
            parts = []
        for p in parts:  # a step can pass through more than one address
            for k in ("hits", "pixel", "blocked"):
                step[k] += [{**r, "t": r["t"] + p["start"]} for r in p[k]]
            step["query"].update(p["query"])
            step["end"] = max(step["end"], p["start"] + p["end"])
        clock += step["end"] + 1
        out.append(step)
    return {"site": cap["site"], "traffic": True, "region": region, "choice": choice, "gpc": False, "steps": out}


def walk(config: dict, chrome: str | None = None, headless: bool = True, choice: str = "accept") -> dict:
    from playwright.sync_api import sync_playwright

    from .walker import find_chrome

    check_config(config)
    steps = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, executable_path=chrome or find_chrome())
        page = browser.new_page()
        hits, pixel, requests = [], [], []

        def on_request(req):
            body = (req.post_data_buffer or b"").decode("utf-8", "replace")
            if GA4_PATH.search(urlsplit(req.url).path) or _is_meta(req.url):
                requests.append({"startedDateTime": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "request": {"url": req.url, "postData": {"text": body}}})
            if GA4_PATH.search(urlsplit(req.url).path):
                hits.extend(parse_ga4(req.url, body))
            elif _is_meta(req.url):
                m = parse_meta(req.url, body)
                if m:
                    pixel.append(m)

        page.on("request", on_request)
        for i, step in enumerate(config["steps"]):
            hits.clear()
            pixel.clear()
            requests.clear()
            page.goto(step["url"], wait_until="networkidle")
            button = config.get("consent", {}).get(choice) or (config.get("consent", {}).get("click") if choice == "accept" else None)
            if i == 0 and button:
                page.click(button)
            for act in step.get("actions", []):
                if "click" in act:
                    page.click(act["click"])
                elif "fill" in act:
                    page.fill(act["fill"][0], act["fill"][1])
                elif "wait" in act:
                    page.wait_for_timeout(act["wait"])
            page.wait_for_timeout(step.get("settle_ms", 1500))
            data_layer = page.evaluate("JSON.parse(JSON.stringify(window.dataLayer || []))")
            mimic_hits = page.evaluate("window.__hits ? JSON.parse(JSON.stringify(window.__hits)) : []")
            mimic_pixel = page.evaluate("window.__pixel ? JSON.parse(JSON.stringify(window.__pixel)) : []")
            steps.append({"step": step["step"], "page": step["url"], "title": page.title(), "requests": list(requests), "dataLayer": normalise(data_layer),
                          "hits": list(hits) + mimic_hits, "pixel": list(pixel) + mimic_pixel})
        browser.close()
    return {"site": config.get("name", "site"), "steps": steps}


def main() -> int:
    import argparse

    from .report import build

    ap = argparse.ArgumentParser(prog="trackaudit.sitewalk")
    ap.add_argument("config")
    ap.add_argument("--out", default="out/site-report.json")
    args = ap.parse_args()
    cap = walk(json.loads(Path(args.config).read_text()))
    rep = build(cap)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rep, indent=1))
    print(f"{cap['site']}: health {rep['health']}/100, {len(rep['findings'])} findings -> {args.out}")
    for f in rep["findings"]:
        print(f"  {f['id']} {f['severity']:<8} {f['step']:<9} {f['title']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
