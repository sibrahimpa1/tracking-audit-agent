"""The service around the audit: nightly audits, tickets, a daily reconciliation and regression
alerts, as background jobs with roles and a hash-chained audit log.

- Every night a job walks the funnel in a headless browser and audits it. A browser timeout
  retries with backoff. Findings are compared with the night before by fingerprint (rule, step,
  event): what is new, what is gone, what came back.
- Each finding is a ticket in the team's tracker, synced by its own job keyed by fingerprint, so a
  re-run never files a duplicate. A ticket closes only when a later audit no longer sees the
  problem, and reopens if it returns. An analyst can accept a known problem with a reason and an
  expiry date; it stays visible but stops alerting.
- When a finding is new since last night, the service asks GTM which container versions were
  published between the two audits and names the likely cause in the alert.
- Every morning a reconciliation job compares the shop's orders with the purchases GA4 and Meta
  reported for the day before. A gap beyond the tolerance is flagged with its revenue effect and
  linked to the open findings that explain it.
"""
from __future__ import annotations

import calendar
import copy
import json
import logging
import time

from .audit import ROOT
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs, Permanent
from .platform.store import Store
from .report import build

log = logging.getLogger("trackaudit")

USERS = {"ines": {"name": "Ines Moreau", "role": "Analyst"}, "kofi": {"name": "Kofi Mensah", "role": "Developer"},
         "hana": {"name": "Hana Sato", "role": "Marketing lead"}, "ravi": {"name": "Ravi Patel", "role": "Admin"}}
PERMISSIONS = {
    "audit.run": ["Analyst", "Developer", "Admin"], "finding.accept": ["Analyst"], "recon.run": ["Analyst", "Admin"],
    "errors.manage": ["Admin"], "settings.edit": ["Admin"], "read": ["Analyst", "Developer", "Marketing lead", "Admin"],
}
DEFAULT_SETTINGS = {"audit_hour": 2, "recon_hour": 6, "recon_tolerance": 0.15, "alert_channel": "#tracking", "ticket_project": "FERN"}
ENV = {"Browser": ["CHROME"], "GTM API": ["GTM_ACCOUNT_ID", "GTM_CONTAINER_ID", "GOOGLE_APPLICATION_CREDENTIALS"],
       "GA4 Data API": ["GA4_PROPERTY_ID", "GOOGLE_APPLICATION_CREDENTIALS"], "Meta Insights": ["META_PIXEL_ID", "META_ACCESS_TOKEN"],
       "Shop orders": ["SHOP_API_URL", "SHOP_API_TOKEN"], "Jira": ["JIRA_URL", "JIRA_TOKEN"], "Slack": ["SLACK_WEBHOOK_URL"],
       "Claude": ["ANTHROPIC_API_KEY"]}
DAY0 = calendar.timegm((2026, 11, 30, 0, 0, 0))  # Monday


def fmt(ts):
    t = time.gmtime(ts)
    return f"{time.strftime('%a', t)} {t.tm_mday} {time.strftime('%b', t)} {t.tm_hour:02d}:{t.tm_min:02d}"


def day_name(ts):
    t = time.gmtime(ts)
    return f"{time.strftime('%a', t)} {t.tm_mday} {time.strftime('%b', t)}"


def fp(f):
    return f"{f['rule']}:{f['step']}:{f['event']}"


class Service:
    def __init__(self, server_events, store=None, adapters=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=120)
        self.roles = Roles(USERS, PERMISSIONS)
        self.server_events = server_events
        self.adapters = adapters or {k: Mock(k) for k in ENV}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.jobs.handler("audit.nightly")(lambda p, j: self._audit(p))
        self.jobs.handler("ticket.sync")(lambda p, j: self._ticket(p))
        self.jobs.handler("recon.daily")(lambda p, j: self._recon(p))
        self.jobs.handler("notify")(lambda p, j: self.adapters["Slack"].call("send", channel=self.s.setting("alert_channel"), text=p["text"]))

    def _require(self, user, perm):
        try:
            return self.roles.require(user, perm)
        except Forbidden as e:
            self.audit.record(user, "refused", perm, {"why": str(e)}, USERS.get(user, {}).get("role"))
            raise

    def notify(self, text, key):
        self.jobs.enqueue("notify", {"text": text}, key=key)

    # ---------------------------------------------------------------- nightly audit
    def run_audit(self, user, night, base=None):
        """user is None for the nightly schedule; people with audit.run can start one by hand."""
        if user is not None:
            self._require(user, "audit.run")
        return self.jobs.enqueue("audit.nightly", {"night": night, "base": base, "by": user or "scheduler"}, key=f"audit:{night}")

    def _audit(self, p):
        cap = self.adapters["Browser"].call("capture", base=p.get("base"), night=p["night"])
        rep = build(cap, None, server_events=self.server_events)
        found = {fp(f): f for f in rep["findings"]}
        runs = self.s.list("run", limit=1000)
        prev = runs[-1] if runs else None
        before = set(prev["fingerprints"]) if prev else set()
        new, gone = sorted(set(found) - before), sorted(before - set(found))
        cause, between = None, []
        if prev:
            versions = self.adapters["GTM API"].call("versions")
            between = [{"version": v["id"], "name": v["name"], "by": v["by"], "at": fmt(v["published_at"]), "changes": v.get("changes", [])}
                       for v in versions if prev["at"] < v["published_at"] <= self.s.clock()]
            if new and between:
                cause = between[-1]
        run = {"night": p["night"], "at": self.s.clock(), "health": rep["health"], "counts": rep["counts"], "fingerprints": sorted(found),
               "findings": [{"fp": k, "id": f["id"], "rule": f["rule"], "severity": f["severity"], "step": f["step"], "title": f["title"]} for k, f in found.items()],
               "new": new, "gone": gone, "cause": cause, "published": between, "previous": prev and prev["night"]}
        self.s.put("run", p["night"], run, status="done")
        for k, f in found.items():
            t = self.s.get("ticket", k)
            if t is None or t["_status"] == "closed":
                self.jobs.enqueue("ticket.sync", {"fp": k, "action": "reopen" if t else "open", "night": p["night"], "title": f["title"], "severity": f["severity"],
                                                  "fix": f["fix"], "rule": f["rule"], "step": f["step"]}, key=f"ticket:{k}:{p['night']}")
        for k in gone:
            t = self.s.get("ticket", k)
            if t and t["_status"] in ("open", "accepted"):
                self.jobs.enqueue("ticket.sync", {"fp": k, "action": "close", "night": p["night"]}, key=f"ticket:{k}:{p['night']}")
        alerting = [k for k in new if (self.s.get("ticket", k) or {}).get("_status") != "accepted"]
        if prev and alerting:
            crit = [found[k]["title"] for k in alerting]
            why = f" Likely cause: GTM version {cause['version']} ({cause['name']}) published {cause['at']} by {cause['by']}." if cause else ""
            self.notify(f"Tracking regression on {p['night']}: {'; '.join(crit)}.{why}", f"notify:regression:{p['night']}")
            self.audit.record("system", "regression.detected", f"run:{p['night']}", {"new": alerting, "cause": cause and cause["version"]})
        log.info("audit done", extra={"ctx": {"night": p["night"], "health": rep["health"], "new": len(new), "gone": len(gone)}})
        return {"health": rep["health"], "new": len(new), "gone": len(gone)}

    # ---------------------------------------------------------------- tickets
    def _ticket(self, p):
        t = self.s.get("ticket", p["fp"])
        proj = self.s.setting("ticket_project")
        if p["action"] == "open":
            n = len(self.s.list("ticket", limit=1000)) + 101
            self.adapters["Jira"].call("create", key=f"{proj}-{n}", summary=p["title"])
            data = {"fp": p["fp"], "key": f"{proj}-{n}", "title": p["title"], "severity": p["severity"], "rule": p["rule"], "step": p["step"], "fix": p["fix"],
                    "history": [{"at": self.s.clock(), "what": f"opened by the {p['night']} audit"}]}
            self.s.put("ticket", p["fp"], data, status="open")
        else:
            data = {k: v for k, v in t.items() if not k.startswith("_")}
            if p["action"] == "close" and t["_status"] == "closed":
                return {"skipped": "already closed"}
            self.adapters["Jira"].call("transition", key=t["key"], to="Done" if p["action"] == "close" else "Reopened")
            what = (f"closed: the {p['night']} audit no longer sees it" if p["action"] == "close" else f"reopened: back in the {p['night']} audit")
            data["history"] = t["history"] + [{"at": self.s.clock(), "what": what}]
            self.s.put("ticket", p["fp"], data, status="closed" if p["action"] == "close" else "open")
        self.audit.record("system", f"ticket.{p['action']}", f"ticket:{data['key']}", {"fp": p["fp"]})
        return {"ticket": data["key"], "action": p["action"]}

    def accept(self, user, fprint, reason, until):
        """Accept a known problem: it stays on the ticket list but stops alerting until the date."""
        self._require(user, "finding.accept")
        t = self.s.get("ticket", fprint)
        if t is None or t["_status"] != "open":
            raise KeyError(fprint)
        if not reason.strip():
            raise ValueError("say why the risk is accepted")
        data = {k: v for k, v in t.items() if not k.startswith("_")}
        data.update(accepted={"by": user, "reason": reason.strip(), "until": until})
        data["history"] = t["history"] + [{"at": self.s.clock(), "what": f"risk accepted by {USERS[user]['name']} until {until}"}]
        self.s.put("ticket", fprint, data, status="accepted")
        self.adapters["Jira"].call("comment", key=t["key"], text=reason)
        self.audit.record(user, "finding.accepted", f"ticket:{t['key']}", {"reason": reason.strip(), "until": until}, USERS[user]["role"])

    # ---------------------------------------------------------------- reconciliation
    def run_recon(self, user, day):
        self._require(user, "recon.run")
        return self.jobs.enqueue("recon.daily", {"day": day}, key=f"recon:{day}")

    def _recon(self, p):
        orders = self.adapters["Shop orders"].call("orders", day=p["day"])
        ga4 = self.adapters["GA4 Data API"].call("purchases", day=p["day"])
        meta = self.adapters["Meta Insights"].call("purchases", day=p["day"])
        consent = orders["consent_rate"]
        exp_ga4 = orders["count"] * consent
        exp_meta = orders["count"] * orders["meta_match_rate"]
        tol = self.s.setting("recon_tolerance")
        gap_ga4, gap_meta = ga4["count"] / exp_ga4 - 1, meta["count"] / exp_meta - 1
        # the problems live that day: the audit at its start and the one at its end
        nights = [r for r in self.s.list("run", limit=1000) if r["night"] == p["day"] or r["previous"] == p["day"]]
        live = set().union(*[r["fingerprints"] for r in nights]) if nights else set()
        open_t = [t for t in self.s.list("ticket", limit=1000) if t["fp"] in live and t["rule"] in ("duplicate_event", "capi_dedup", "missing_event", "consent_leak")]
        flags = []
        if abs(gap_ga4) > tol:
            flags.append({"source": "GA4", "gap": round(gap_ga4, 3), "revenue": round(ga4["revenue"] - orders["revenue"] * consent, 2),
                          "explained_by": [t["key"] for t in open_t if t["step"] == "purchase" and t["rule"] != "capi_dedup"]})
        if abs(gap_meta) > tol:
            flags.append({"source": "Meta", "gap": round(gap_meta, 3), "explained_by": [t["key"] for t in open_t if t["rule"] == "capi_dedup" and t["step"] == "purchase"]})
        rec = {"day": p["day"], "orders": orders["count"], "revenue": orders["revenue"], "ga4": ga4["count"], "ga4_revenue": ga4["revenue"], "meta": meta["count"],
               "expected_ga4": round(exp_ga4, 1), "expected_meta": round(exp_meta, 1), "gap_ga4": round(gap_ga4, 3), "gap_meta": round(gap_meta, 3), "flags": flags}
        self.s.put("recon", p["day"], rec, status="flagged" if flags else "ok")
        if flags:
            self.notify(f"Reconciliation {p['day']}: " + "; ".join(f"{f['source']} purchases {f['gap']:+.0%} against orders" + (f" (open: {', '.join(f['explained_by'])})" if f["explained_by"] else "") for f in flags),
                        f"notify:recon:{p['day']}")
        return {"flags": len(flags)}

    # ---------------------------------------------------------------- admin
    def error_action(self, user, job_id, what):
        self._require(user, "errors.manage")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, user)

    def update_setting(self, user, k, v):
        self._require(user, "settings.edit")
        if k not in DEFAULT_SETTINGS:
            raise KeyError(k)
        old = self.s.setting(k)
        self.s.set_setting(k, v)
        self.audit.record(user, "setting.changed", f"setting:{k}", {"from": old, "to": v}, USERS[user]["role"])

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]


# ---------------------------------------------------------------- the demo week
DAYS = ["Mon 30 Nov", "Tue 1 Dec", "Wed 2 Dec", "Thu 3 Dec", "Fri 4 Dec", "Sat 5 Dec", "Sun 6 Dec"]
ORDERS = [212, 198, 205, 221, 240, 263, 187]
AOV = [61.4, 58.9, 63.2, 60.1, 62.7, 57.8, 64.5]
GA4_DUP = [1.0, 0.75, 0.0, 0.3, 0.4, 0.0, 0.0]   # share of orders the duplicate purchase tag counted twice that day
META_DUP = [1.0, 0.75, 0.0, 0.0, 0.0, 0.0, 0.0]  # share Meta counted twice (pixel and CAPI without a shared eventID)
CONSENT, META_MATCH = 0.82, 0.9


def captures():
    from .report import load_capture
    buggy = load_capture()
    fixed = load_capture(ROOT / "recordings" / "captures-fixed.json")
    regressed = copy.deepcopy(fixed)
    st = regressed["steps"][-1]
    st["dataLayer"].append(copy.deepcopy(next(x for x in st["dataLayer"] if x.get("event") == "purchase")))
    st["hits"].append(copy.deepcopy(st["hits"][-1]))
    return {"buggy": buggy, "fixed": fixed, "regressed": regressed}


NIGHTS = {"Mon 30 Nov": "buggy", "Tue 1 Dec": "buggy", "Wed 2 Dec": "fixed", "Thu 3 Dec": "fixed", "Fri 4 Dec": "regressed", "Sat 5 Dec": "fixed", "Sun 6 Dec": "fixed"}
GTM_VERSIONS = [
    {"id": 41, "name": "Consent mode v2 and Meta CAPI event IDs", "by": "Kofi Mensah", "published_at": DAY0 + 86400 + 18 * 3600 + 20 * 60,
     "changes": ["consent default denied before any tag", "event_id passed to pixel and CAPI", "add_to_cart trigger renamed", "user_email variable removed"]},
    {"id": 42, "name": "Black Friday banner tags", "by": "Leo Brandt (agency)", "published_at": DAY0 + 3 * 86400 + 16 * 3600 + 40 * 60,
     "changes": ["new tag: GA4 purchase (agency copy)", "new trigger: thank-you page view", "new tag: banner impressions"]},
    {"id": 43, "name": "Roll back to version 41", "by": "Kofi Mensah", "published_at": DAY0 + 4 * 86400 + 9 * 3600 + 30 * 60, "changes": ["restores version 41"]},
]


def demo_run():
    """One week of nightly audits on the demo shop, with a fake clock. Monday night finds the planted
    bugs and files a ticket per finding; Ines accepts the incomplete bundle item as a known problem.
    Tuesday's browser times out once and retries. Kofi publishes the fixes (GTM version 41) on
    Tuesday evening, so Wednesday's audit closes most tickets. On Thursday afternoon the agency
    publishes version 42 with a second purchase tag; Friday's audit reopens the duplicate purchase
    ticket and names version 42, and the morning reconciliation shows GA4 purchases above orders.
    Kofi rolls back; Saturday's audit closes it again. Roles are refused along the way."""
    from . import capi
    from .platform import logs
    logs.setup()
    clock = [float(DAY0)]
    tick = lambda sec: clock.__setitem__(0, clock[0] + sec)  # noqa: E731
    caps = captures()

    def capture(night, base=None):
        return caps[NIGHTS[night]]

    def shop(day, **kw):
        i = DAYS.index(day)
        return {"count": ORDERS[i], "revenue": round(ORDERS[i] * AOV[i], 2), "consent_rate": CONSENT, "meta_match_rate": META_MATCH}

    def ga4(day, **kw):
        i = DAYS.index(day)
        n = ORDERS[i] * CONSENT * (1 + GA4_DUP[i])
        return {"count": round(n), "revenue": round(n * AOV[i], 2)}

    def meta(day, **kw):
        i = DAYS.index(day)
        return {"count": round(ORDERS[i] * META_MATCH * (1 + META_DUP[i]))}

    adapters = {k: Mock(k) for k in ENV}
    adapters["Browser"] = Mock("Browser", {"capture": capture})
    adapters["GTM API"] = Mock("GTM API", {"versions": lambda **kw: [v for v in GTM_VERSIONS if v["published_at"] <= clock[0]]})
    adapters["Shop orders"] = Mock("Shop orders", {"orders": shop})
    adapters["GA4 Data API"] = Mock("GA4 Data API", {"purchases": ga4})
    adapters["Meta Insights"] = Mock("Meta Insights", {"purchases": meta})
    svc = Service(capi.load_server(), Store(clock=lambda: clock[0]), adapters)

    def attempt(fn, *a):
        try:
            return fn(*a)
        except (Forbidden, ValueError, KeyError) as e:
            log.info("refused", extra={"ctx": {"action": fn.__name__, "why": str(e)}})

    def until(ts):
        while clock[0] < ts:
            svc.jobs.run_due()
            tick(60)
        svc.jobs.run_due()

    for i, night in enumerate(DAYS):
        until(DAY0 + i * 86400 + 2 * 3600)
        if night == "Tue 1 Dec":
            adapters["Browser"].fail_next(1, TimeoutError("page.goto: Timeout 30000ms exceeded (checkout.html)"))
        svc.run_audit(None, night)
        if night == "Mon 30 Nov":
            adapters["Jira"].fail_next(1, ConnectionError("503 Service Unavailable from Jira"))
        if i > 0:
            until(DAY0 + i * 86400 + 6 * 3600)
            svc.run_recon("ravi", DAYS[i - 1])
        if night == "Mon 30 Nov":
            until(DAY0 + 10 * 3600)
            attempt(svc.accept, "hana", "item_incomplete:home:view_item_list", "Bundle has no SKU.", "2027-01-15")
            svc.accept("ines", "item_incomplete:home:view_item_list",
                       "Gift bundles have no SKU in the PIM yet; the catalogue team adds them in January.", "2027-01-15")
        if night == "Fri 4 Dec":
            until(DAY0 + 4 * 86400 + 9 * 3600)
            attempt(svc.error_action, "kofi", 1, "retry")
            attempt(svc.update_setting, "ines", "recon_tolerance", 0.3)
    until(DAY0 + 7 * 86400 + 6 * 3600)
    svc.run_recon("ines", DAYS[-1])
    svc.run_recon("ravi", DAYS[-1])                                      # already ran: one job
    until(DAY0 + 7 * 86400 + 6 * 3600 + 600)
    svc.update_setting("ravi", "recon_tolerance", 0.12)
    return svc


def _dump(svc):  # pragma: no cover - debugging aid
    print(json.dumps({"runs": svc.s.list("run"), "tickets": svc.s.list("ticket"), "recon": svc.s.list("recon")}, indent=1, default=str))
