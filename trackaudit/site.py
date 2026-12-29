"""The app as one HTML file: data, engine and UI inline, nothing loaded from elsewhere.

The page gets the recorded sessions and the containers, not finished results: web/engine.js replays
them in the browser, so any visitor, version or draft can be opened."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from . import capi, consent, containers, gtm
from .audit import ROOT, load_plan
from .explain import explain_all
from .report import AREA, build as build_report
from .watch import SLOT, headline

WEB = Path(__file__).resolve().parent / "web"


def _sessions() -> dict:
    """The site's side of each recording; what the tags sent is computed in the page."""
    from .demo_orders import sessions
    keep = ("step", "page", "title", "dataLayer", "times", "calls", "end")
    return {shop: {v: {**c, "steps": [{k: s[k] for k in keep} for s in c["steps"]]} for v, c in every.items()} for shop, every in sessions().items()}


def _explanations(plan: dict) -> dict:
    from .service import captures
    out = {}
    for cap in captures().values():
        rep = build_report(cap, None, server_events=capi.load_server())
        for f in rep["findings"]:
            out.setdefault(f"{f['rule']}:{f['step']}:{f['event']}", {"text": f["explanation"], "fix": f["fix"], "source": f["explanation_source"], "problems": f["explanation_problems"]})
    return out


def _orders(svc) -> list:
    """One short row per order; see the columns in app.js."""
    from .service import DAY0, DAYS
    regions, rows = list(consent.REGIONS), []
    for day in DAYS:
        b = svc.s.get("ledger", day)
        for o, g, m in zip(b["orders"], b["ga4"]["orders"], b["meta"]["orders"]):
            rows.append([o["id"], round((o["at"] - DAY0) / 60), o["value"], regions.index(o["region"]), o["choice"], int(o["refunded"]),
                         g["count"], g["effects"], m["count"], m["effects"], [[tx, c] for tx, c in zip(g["extra"], g["extra_cents"]) if tx != o["id"]], o["client_id"]])
    return rows


def payload() -> dict:
    from .platform import logs
    from .service import DAY0, DAYS, DEFAULT_SETTINGS, GTM_VERSIONS, NIGHTS, USERS, demo_run, fmt, live_version
    logs.RECENT.clear()
    svc, plan = demo_run(), load_plan()
    hours = lambda ts: round((ts - DAY0) / 3600, 2)  # noqa: E731
    jobs = sorted(svc.jobs.list(limit=1000), key=lambda j: j["id"])
    failed = {entry["job"]: entry.get("error") for entry in reversed(logs.RECENT) if entry.get("msg") == "job failed"}
    guard = {r["version"]: r for r in svc.s.list("release")}
    # the watch runs every half hour; its jobs would bury the others
    jobs = [j for j in jobs if j["kind"] != "watch.purchases"]
    clean = lambda d: {k: v for k, v in d.items() if not k.startswith("_")}  # noqa: E731
    return {
        "site": "Fernhill Goods", "plan": plan, "server": capi.load_server(), "areas": AREA,
        "sample": json.loads((ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8")),
        "containers": containers.versions(gtm.load()), "sessions": _sessions(), "explanations": _explanations(plan),
        "regions": consent.REGIONS, "choices": consent.CHOICES, "policy": consent.POLICY, "mix": consent.MIX,
        "nights": [{"night": r["night"], "at": hours(r["at"]), "shop": "shop" if NIGHTS[r["night"]] == "buggy" else "shop-fixed", "version": live_version(r["at"]),
                    "health": r["health"], "counts": r["counts"], "new": r["new"], "gone": r["gone"], "cause": r["cause"] and r["cause"]["version"], "previous": r["previous"]}
                   for r in svc.s.list("run")],
        "releases": [{"version": v["id"], "name": v["name"], "by": v["by"], "at": hours(v["published_at"]), "when": fmt(v["published_at"]),
                      "status": guard[str(v["id"])]["_status"], "change": guard[str(v["id"])]["change"], "took": round((guard[str(v["id"])]["seen"] - v["published_at"]) / 60)} for v in GTM_VERSIONS],
        "changes": [dict({k: v for k, v in clean(c).items() if k not in ("container", "hash", "base_hash", "at")}, status=c["_status"], when=fmt(c["at"]), base=int(c["base"]),
                         history=[{"when": fmt(h["at"]), "what": h["what"]} for h in c["history"]]) for c in svc.s.list("change")],
        "watch": {"slots": [[x["expected"], x["counted"]] for x in sorted(svc.s.list("slot"), key=lambda x: x["at"])][:len(DAYS) * 48], "size": SLOT / 3600,
                  "incidents": [dict(clean(i), says=headline(i), **{k: i[k] and hours(i[k]) for k in ("from", "to", "seen")}, since=fmt(i["from"]), until=i["to"] and fmt(i["to"])) for i in svc.s.list("incident")]},
        "planVersion": svc.plan_version(), "today": fmt(svc.s.clock()),
        "tickets": [dict(clean(t), status=t["_status"], history=[{"at": hours(h["at"]), "when": fmt(h["at"]), "what": h["what"]} for h in t["history"]])
                    for t in sorted(svc.s.list("ticket"), key=lambda t: t["key"])],
        "recon": [dict(clean(r), status=r["_status"]) for r in svc.s.list("recon")], "days": DAYS, "orders": _orders(svc),
        "admin": {"users": USERS, "roles": svc.roles.matrix(), "integrations": svc.integrations(), "verify": svc.audit.verify(),
                  "settings": {k: svc.s.setting(k) for k in DEFAULT_SETTINGS},
                  "jobs": [{"id": j["id"], "kind": j["kind"], "status": j["status"], "attempts": j["attempts"], "at": fmt(j["created_at"]), "error": failed.get(j["id"]),
                            "what": j["payload"].get("night") or j["payload"].get("day") or j["payload"].get("text", "").split(". ")[0]} for j in jobs],
                  "audit": [{"at": fmt(e["at"]), "actor": USERS.get(e["actor"], {}).get("name", e["actor"]), "action": e["action"], "target": e["target"], "detail": e["detail"], "hash": e["hash"][:12]}
                            for e in svc.audit.entries(limit=500)],
                  "logs": [{k: v for k, v in entry.items() if k != "ts"} for entry in list(logs.RECENT)[-60:]]}}


def build(out: Path, data: dict | None = None) -> Path:
    data = payload() if data is None else data
    engine, app = ((WEB / f).read_text(encoding="utf-8") for f in ("engine.js", "app.js"))
    app = (WEB / "har.js").read_text(encoding="utf-8") + app
    sha = lambda s: "'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'"  # noqa: E731
    csp = f"default-src 'none'; script-src {sha(engine)} {sha(app)}; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"
    html = (WEB / "app.html").read_text(encoding="utf-8")
    font = base64.b64encode((WEB / "fonts" / "manrope-latin-wght-normal.woff2").read_bytes()).decode()
    face = f'@font-face{{font-family:"Manrope Variable";src:url(data:font/woff2;base64,{font}) format("woff2");font-weight:200 800;font-display:swap}}\n'
    parts = {"/*CSP*/": csp, "/*FONT*/": face, "/*ICONS*/": (WEB / "icons.svg").read_text(encoding="utf-8"), "/*CSS*/": (WEB / "app.css").read_text(encoding="utf-8"), "/*ENGINE*/": engine, "/*APP*/": app,
             "/*DATA*/": json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")}
    for mark, text in parts.items():
        head, _, tail = html.partition(mark)
        html = head + text + tail
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
