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
- After the audit every other kind of visitor is recorded and judged by its region's consent rule.
- The tracking plan is versioned. Container changes are reviewed and matched with what goes live
  (changes.py), and purchases are compared with orders every half hour (watch.py).
"""
from __future__ import annotations

import calendar
import datetime
import logging
import re
import time

from . import consent, containers, demo_orders, gtm, ledger, plans, watch
from .audit import ROOT, load_plan, redact
from .changes import Changes
from .har import audit_har
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs, Permanent
from .platform.store import Conflict, Store
from .preview import preview
from .report import build
from .simulate import simulate

log = logging.getLogger("trackaudit")

USERS = {"ines": {"name": "Ines Moreau", "role": "Analyst"}, "kofi": {"name": "Kofi Mensah", "role": "Developer"},
         "hana": {"name": "Hana Sato", "role": "Marketing lead"}, "ravi": {"name": "Ravi Patel", "role": "Admin"}}
PERMISSIONS = {
    "audit.run": ["Analyst", "Developer", "Admin"], "change.propose": ["Analyst", "Developer", "Admin"], "change.approve": ["Analyst", "Admin"], "plan.edit": ["Analyst", "Admin"], "finding.accept": ["Analyst"], "recon.run": ["Analyst", "Admin"],
    "errors.manage": ["Admin"], "settings.edit": ["Admin"], "worker.run": ["Admin"], "container.preview": ["Analyst", "Developer", "Admin"], "recording.audit": ["Analyst", "Developer", "Admin"], "read": ["Analyst", "Developer", "Marketing lead", "Admin"],
}
DEFAULT_SETTINGS = {"audit_hour": 2, "recon_hour": 6, "recon_tolerance": 0.15, "alert_channel": "#tracking", "ticket_project": "FERN", "watch": True}
SETTING_CHECKS = {
    "audit_hour": lambda v: type(v) is int and 0 <= v <= 23,
    "recon_hour": lambda v: type(v) is int and 0 <= v <= 23,
    "recon_tolerance": lambda v: type(v) in (int, float) and 0 < v <= 1,
    "alert_channel": lambda v: isinstance(v, str) and re.fullmatch(r"#[\w-]{1,79}", v),
    "watch": lambda v: type(v) is bool,
    "ticket_project": lambda v: isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9]{1,9}", v),
}
MAX_ACCEPT_DAYS = 366
KEEP_SESSIONS = 14  # nights of recorded visits to keep
KEEP_SLOTS = 14 * 48
ENV = {"Browser": ["CHROME"], "GTM API": ["GTM_ACCOUNT_ID", "GTM_CONTAINER_ID", "GOOGLE_APPLICATION_CREDENTIALS"],
       "GA4 Data API": ["GA4_PROPERTY_ID", "GOOGLE_APPLICATION_CREDENTIALS"], "Meta Insights": ["META_PIXEL_ID", "META_ACCESS_TOKEN"],
       "Shop orders": ["SHOP_API_URL", "SHOP_API_TOKEN"], "Jira": ["JIRA_URL", "JIRA_EMAIL", "JIRA_TOKEN", "JIRA_PROJECT"], "Slack": ["SLACK_WEBHOOK_URL"], "Webhook": ["TALLY_WEBHOOK_URL", "TALLY_WEBHOOK_SECRET"],
       "Claude": ["ANTHROPIC_API_KEY"]}
DAY0 = calendar.timegm((2026, 11, 30, 0, 0, 0))  # Monday


def fmt(ts):
    t = time.gmtime(ts)
    return f"{time.strftime('%a', t)} {t.tm_mday} {time.strftime('%b', t)} {t.tm_hour:02d}:{t.tm_min:02d}"


def day_name(ts):
    t = time.gmtime(ts)
    return f"{time.strftime('%a', t)} {t.tm_mday} {time.strftime('%b', t)}"


def slack_text(s):
    """Event names come from the audited site: '<!channel>' or a link must arrive as plain text."""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _gap(reported, expected):
    """Relative gap; a day without orders is only a problem when purchases were reported anyway."""
    if expected:
        return reported / expected - 1
    return 1.0 if reported else 0.0


def fp(f):
    return f"{f['rule']}:{f['step']}:{f['event']}"


class Service:
    def __init__(self, server_events, store=None, adapters=None, allowed_bases=()):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=120)
        self.roles = Roles(USERS, PERMISSIONS)
        self.server_events, self.allowed_bases = server_events, list(allowed_bases)
        self.adapters = adapters or {k: Mock(k) for k in ENV}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.jobs.handler("audit.nightly")(lambda p, j: self._audit(p))
        self.jobs.handler("ticket.sync")(lambda p, j: self._ticket(p))
        self.jobs.handler("ticket.comment")(lambda p, j: self.adapters["Jira"].call("comment", key=p["key"], text=p["text"]))
        self.changes = Changes(self)
        self.jobs.handler("visitors.record")(lambda p, j: self._visitors(p))
        self.jobs.handler("release.check")(lambda p, j: self.changes.check(p))
        self.jobs.handler("watch.purchases")(lambda p, j: self._watch(p))
        self.jobs.handler("webhook")(lambda p, j: self.adapters["Webhook"].call("post", event=p))
        self.jobs.handler("recon.daily")(lambda p, j: self._recon(p))
        self.jobs.handler("notify")(lambda p, j: self.adapters["Slack"].call("send", channel=self.s.setting("alert_channel"), text=slack_text(p["text"])))

    def _require(self, user, perm):
        try:
            return self.roles.require(user, perm)
        except Forbidden as e:
            self.audit.record(user, "refused", perm, {"why": str(e)}, USERS.get(user, {}).get("role"))
            raise

    def notify(self, text, key):
        self.jobs.enqueue("notify", {"text": text}, key=key)

    def emit(self, kind, data, key):
        """Tell the outside. The ID stays the same on a retry, so the receiver can drop repeats."""
        if self.adapters["Webhook"].status()["mode"] != "off":
            self.jobs.enqueue("webhook", {"id": f"evt_{key}", "type": kind, "at": int(self.s.clock()), "data": data}, key=f"webhook:{key}")

    # ---------------------------------------------------------------- the tracking plan
    def plan(self):
        got = self.s.last("plan")
        return {k: v for k, v in got["plan"].items()} if got else load_plan()

    def plan_version(self):
        got = self.s.last("plan")
        return got["version"] if got else 1

    def _reference(self):
        """The last recorded visit of a buyer who accepted everything."""
        got = self.s.get("session", "latest") or {}
        return got.get("EEA/accept") or next((v for k, v in got.items() if not k.startswith("_")), None)

    def check_plan(self, user, draft):
        """What the draft changes and what the last recorded visit would look like under it."""
        self._require(user, "read")
        now, visit = self.plan(), self._reference()
        new = plans.clean(draft, now)
        return {"plan": new, "changes": plans.diff(now, new), "impact": plans.impact(now, new, visit) if visit else None, "version": self.plan_version()}

    def save_plan(self, user, draft, version, note=""):
        """version is the one the editor started from; a plan someone else saved since is not overwritten."""
        who = self._require(user, "plan.edit")
        with self.s.tx():
            now = self.plan_version()
            if version != now:
                raise Conflict(f"plan version {now}")
            out = self.check_plan(user, draft)
            if not out["changes"]:
                raise ValueError("Nothing changed.")
            if self.s.last("plan") is None:
                self.s.put("plan", f"{1:06d}", {"version": 1, "plan": load_plan(), "by": "system", "at": self.s.clock(), "note": "", "changes": []})
            self.s.put("plan", f"{now + 1:06d}", {"version": now + 1, "plan": out["plan"], "by": user, "at": self.s.clock(), "note": str(note or "").strip()[:500], "changes": out["changes"][:200]})
            self.audit.record(user, "plan.changed", f"plan:{now + 1}", {"changes": out["changes"][:20]}, who["role"])
        return {"version": now + 1, "changes": out["changes"]}

    # ---------------------------------------------------------------- nightly audit
    def run_audit(self, user, night, base=None):
        """user is None for the nightly schedule; people with audit.run can start one by hand."""
        if user is not None:
            self._require(user, "audit.run")
        if base:  # the browser opens this address from inside your network
            base = base.rstrip("/") + "/"
            if base not in self.allowed_bases:
                raise ValueError("That shop is not on the list. Add it to TALLY_ALLOWED_BASES.")
        return self.jobs.enqueue("audit.nightly", {"night": night, "base": base, "by": user or "scheduler"}, key=f"audit:{night}")

    def _audit(self, p):
        cap = self.adapters["Browser"].call("capture", base=p.get("base"), night=p["night"])
        plan = self.plan()
        rep = build(cap, None, server_events=self.server_events, plan=plan)
        found = {fp(f): f for f in rep["findings"]}
        prev = self.s.last("run", exclude_id=p["night"])
        before = set(prev["fingerprints"]) if prev else set()
        new, gone = sorted(set(found) - before), sorted(before - set(found))
        cause, between = None, []
        if prev:
            versions = self.adapters["GTM API"].call("versions") or [  # the API gives no publish times; the guard saw them
                {"id": r["version"], "name": r["name"], "by": r["by"], "published_at": r["at"], "changes": r.get("lines", [])} for r in self.s.list("release") if r["_status"] != "first"]
            between = [{"version": v["id"], "name": v["name"], "by": v["by"], "at": fmt(v["published_at"]), "changes": v.get("changes", [])}
                       for v in versions if prev["at"] < v["published_at"] <= self.s.clock()]
            if new and between:
                cause = between[-1]
        run = {"night": p["night"], "at": self.s.clock(), "health": rep["health"], "counts": rep["counts"], "fingerprints": sorted(found),
               "findings": [{"fp": k, "id": f["id"], "rule": f["rule"], "severity": f["severity"], "step": f["step"], "title": f["title"]} for k, f in found.items()],
               "new": new, "gone": gone, "cause": cause, "published": between, "previous": prev and prev["night"], "plan": self.plan_version()}
        deploys = [d["ref"] for d in self.s.list("deploy") if prev and prev["at"] < d["at"] <= self.s.clock()]
        # one transaction: a crash leaves either the whole night or nothing for the retry to redo
        with self.s.tx():
            self.s.put("run", p["night"], run, status="done")
            seen = {f"{cap.get('region', 'EEA')}/{cap.get('choice', 'accept')}": redact(cap, plan)}
            self.s.put("session", "latest", seen, status="done")
            self.s.put("session", f"night:{p['night']}", seen)
            for old in self.s.page("session", limit=100, offset=KEEP_SESSIONS + 1)["items"]:
                if old["_id"] != "latest":
                    self.s.drop("session", old["_id"])
            self.jobs.enqueue("visitors.record", {"night": p["night"], "base": p.get("base")}, key=f"visitors:{p['night']}")
            tickets = {t["fp"]: t for t in self.s.list("ticket")}
            ended = self._end_acceptances(tickets)
            for k, f in found.items():
                t = tickets.get(k)
                if t is None or t["_status"] in ("closed", "filing"):  # filing: Jira never confirmed it
                    self.jobs.enqueue("ticket.sync", {"fp": k, "action": "reopen" if t and t["_status"] == "closed" else "open", "night": p["night"], "title": f["title"], "severity": f["severity"],
                                                      "fix": f["fix"], "detail": f["detail"], "rule": f["rule"], "step": f["step"]}, key=f"ticket:{k}:{p['night']}")
            for k, t in tickets.items():  # every ticket still open, not only last night's findings
                if k not in found and t["_status"] != "closed":
                    self.jobs.enqueue("ticket.sync", {"fp": k, "action": "close", "night": p["night"]}, key=f"ticket:{k}:{p['night']}")
            alerting = [k for k in new if (tickets.get(k) or {}).get("_status") != "accepted"]
            if prev and alerting:
                titles = [found[k]["title"] for k in alerting]
                why = f" Likely cause: GTM version {cause['version']} ({cause['name']}) published {cause['at']}" + (f" by {cause['by']}." if cause["by"] else ".") if cause else f" Site released since: {', '.join(deploys[-3:])}." if deploys else ""
                self.notify(f"Tracking regression on {p['night']}: {'; '.join(titles)}.{why}", f"notify:regression:{p['night']}")
                self.audit.record("system", "regression.detected", f"run:{p['night']}", {"new": alerting, "cause": cause and cause["version"]})
                self.emit("tracking.regression", {"night": p["night"], "health": rep["health"], "new": titles, "cause": cause and str(cause["version"])}, f"regression:{p['night']}")
            still = [k for k in ended if k in found]
            if still:
                self.notify("Accepted until today and still broken: " + "; ".join(found[k]["title"] for k in still), f"notify:acceptance:{p['night']}")
        log.info("audit done", extra={"ctx": {"night": p["night"], "health": rep["health"], "new": len(new), "gone": len(gone)}})
        return {"health": rep["health"], "new": len(new), "gone": len(gone)}

    def _visitors(self, p):
        """Every other kind of visitor, judged by what their region allows."""
        every = self.adapters["Browser"].call("visitors", base=p.get("base"), night=p["night"])
        if not isinstance(every, dict) or "ok" in every:
            return {"skipped": "only one kind of visitor is recorded"}
        plan, leaks, losses = self.plan(), [], []
        for k, cap in every.items():
            for vendor, j in (consent.judge_traffic(cap) if cap.get("traffic") else consent.judge(cap, consent.POLICY.get(cap["region"], "opt-in"))).items():
                leaks += [{"visitor": k, "vendor": vendor, "step": x["step"], "event": redact(x["event"], plan)} for x in j["leaks"]]
                losses += [{"visitor": k, "vendor": vendor, "step": x["step"], "event": redact(x["event"], plan)} for x in j["losses"]]
        safe = {k: redact(cap, plan) for k, cap in every.items()}
        with self.s.tx():
            before = self.s.page("consent", limit=1)["items"]
            old = {tuple(sorted(x.items())) for x in before[0]["leaks"]} if before else set()
            self.s.put("consent", p["night"], {"night": p["night"], "leaks": leaks, "losses": losses, "visitors": len(every)}, status="leaks" if leaks else "ok")
            for name in ("latest", f"night:{p['night']}"):
                if name != "latest" or (self.s.last("run") or {}).get("night") == p["night"]:
                    now = {k: v for k, v in (self.s.get("session", name) or {}).items() if not k.startswith("_")}
                    self.s.put("session", name, {**now, **safe})
            new = [x for x in leaks if tuple(sorted(x.items())) not in old]
            if new and before:
                who = sorted({x["visitor"] for x in new})
                self.notify(f"{len(new)} events now reach GA4 or Meta without permission, for {', '.join(who[:4])}" + (f" and {len(who) - 4} more" if len(who) > 4 else ""), f"notify:consent:{p['night']}")
                self.emit("consent.leak", {"night": p["night"], "leaks": new[:100]}, f"consent:{p['night']}")
        return {"visitors": len(every), "leaks": len(leaks), "losses": len(losses)}

    # ---------------------------------------------------------------- purchases against orders, all day
    def run_watch(self, start):
        """Queue the half hour that began at start."""
        return self.jobs.enqueue("watch.purchases", {"at": start}, key=f"watch:{int(start)}")

    def can_watch(self):
        return self.s.setting("watch") and all(self.adapters[k].status()["mode"] != "off" for k in ("Shop orders", "GA4 Data API"))

    def _watch(self, p):
        a, b, now = p["at"], p["at"] + watch.SLOT, self.s.clock()
        expected = self.adapters["Shop orders"].call("expected", start=a, end=b, now=now)
        counted = self.adapters["GA4 Data API"].call("counted", start=a, end=b, now=now)
        if expected is None or counted is None:
            return {"skipped": "no figures for that half hour"}
        with self.s.tx():
            self.s.put("slot", f"{int(a):012d}", {"at": a, "expected": expected, "counted": counted})
            slots = sorted(self.s.list("slot"), key=lambda x: x["at"])
            for old in slots[:-KEEP_SLOTS]:
                self.s.drop("slot", f"{int(old['at']):012d}")
            known = {i["from"]: i for i in self.s.list("incident")}
            for i in watch.scan(slots[-KEEP_SLOTS:]):
                was = known.get(i["from"])
                since = [r for r in self.s.list("release") if r["_status"] != "first" and i["from"] - 2 * 3600 <= r["at"] <= i["seen"]]
                i["release"] = was["release"] if was else since[-1]["version"] if since else None
                i["seen"] = was["seen"] if was else i["seen"]
                self.s.put("incident", f"{int(i['from']):012d}", i, status="over" if i["to"] else "open")
                if was is None:
                    self.notify(f"{watch.headline(i)} since {fmt(i['from'])}." + (f" GTM {i['release']} went live just before." if i["release"] else ""), f"notify:watch:{int(i['from'])}")
                    self.audit.record("system", "purchases.off", "watch", {"since": fmt(i["from"]), "kind": i["kind"], "release": i["release"]})
                    self.emit("purchases.off", {"kind": i["kind"], "since": i["from"], "expected": i["expected"], "counted": i["counted"], "release": i["release"]}, f"watch:{int(i['from'])}")
                elif i["to"] and not was["to"]:
                    self.notify(f"GA4 purchases match orders again since {fmt(i['to'])}.", f"notify:watch:end:{int(i['from'])}")
                    self.audit.record("system", "purchases.normal", "watch", {"since": fmt(i["to"])})
        return {"expected": expected, "counted": counted}

    # ---------------------------------------------------------------- signed webhooks from outside
    def hook(self, event):
        """The site or the container was released: look now instead of tonight. An event counts once."""
        kind, ref = event.get("type"), str(event.get("ref") or "")
        if kind not in ("site.released", "gtm.published") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,29}", ref) or not re.fullmatch(r"[\w.:-]{8,100}", str(event.get("id") or "")):
            raise ValueError("an event needs id, type (site.released or gtm.published) and ref")
        with self.s.tx():
            if not self.s.first_time(event["id"]):
                return {"duplicate": True}
            self.audit.record("webhook", kind, ref, {"id": event["id"]})
            if kind == "site.released":
                self.s.put("deploy", event["id"], {"ref": ref, "at": self.s.clock()})
        if kind == "gtm.published":
            return {"duplicate": False, "job": self.changes.poll()}
        return {"duplicate": False, "job": self.run_audit(None, f"{time.strftime('%Y-%m-%d', time.gmtime(self.s.clock()))} after {ref}")}

    def _end_acceptances(self, tickets):
        """Accepted risks whose date has passed are open problems again."""
        today = time.strftime("%Y-%m-%d", time.gmtime(self.s.clock()))
        ended = []
        for k, t in tickets.items():
            if t["_status"] == "accepted" and t["accepted"]["until"] <= today:
                data = {x: v for x, v in t.items() if not x.startswith("_") and x != "accepted"}
                data["history"] = t["history"] + [{"at": self.s.clock(), "what": f"acceptance ended {t['accepted']['until']}"}]
                self.s.put("ticket", k, data, status="open", expect_version=t["_version"])
                self.audit.record("system", "acceptance.ended", f"ticket:{t['key']}", {"until": t["accepted"]["until"]})
                t.update(data, _status="open")
                ended.append(k)
        return ended

    # ---------------------------------------------------------------- tickets
    def _ticket(self, p):
        t, action = self.s.get("ticket", p["fp"]), p["action"]
        if (t["_status"] if t else None) in {"open": ("open", "accepted"), "reopen": ("open", "accepted"), "close": (None, "closed")}[action]:
            return {"skipped": "already done"}
        last = self.s.last("run")
        if last and last["night"] != p["night"] and (p["fp"] in last["fingerprints"]) == (action == "close"):
            return {"skipped": f"the {last['night']} audit says otherwise"}  # an old job, retried by hand
        if action == "open":
            if t is None:  # the number is saved before Jira hears about it, so a retry reuses it
                key = f"{self.s.setting('ticket_project')}-{self.s.next_number('ticket', 101)}"
                t = {"fp": p["fp"], "key": key, "title": p["title"], "severity": p["severity"], "rule": p["rule"], "step": p["step"], "fix": p["fix"], "detail": p.get("detail", ""), "history": []}
                self.s.put("ticket", p["fp"], t, status="filing")
                t = self.s.get("ticket", p["fp"])
            made = self.adapters["Jira"].call("create", key=t["key"], summary=p["title"], ref=p["fp"], description=f"{p.get('detail', '')}\n\n{p['fix']}".strip())
            if isinstance(made, dict) and made.get("key"):  # a real tracker numbers its own issues
                t["key"] = made["key"]
            status, what = "open", f"opened by the {p['night']} audit"
        else:
            status = "closed" if action == "close" else "open"
            self.adapters["Jira"].call("transition", key=t["key"], to="Done" if action == "close" else "Reopened")
            what = f"closed: the {p['night']} audit no longer sees it" if action == "close" else f"reopened: back in the {p['night']} audit"
        data = {k: v for k, v in t.items() if not k.startswith("_")}
        data["history"] = t["history"] + [{"at": self.s.clock(), "what": what}]
        if action == "reopen":  # the same symptom can have another cause this time
            data.update({k: p[k] for k in ("title", "severity", "fix", "detail") if k in p})
        with self.s.tx():
            self.s.put("ticket", p["fp"], data, status=status, expect_version=t["_version"])
            self.audit.record("system", f"ticket.{action}", f"ticket:{data['key']}", {"fp": p["fp"]})
        return {"ticket": data["key"], "action": action}

    def accept(self, user, fprint, reason, until):
        """Accept a known problem: it stays on the ticket list but stops alerting until the date."""
        self._require(user, "finding.accept")
        t = self.s.get("ticket", fprint)
        if t is None:
            raise KeyError(fprint)
        if t["_status"] != "open":
            raise ValueError(f"the ticket is {t['_status']}")
        reason = str(reason or "").strip()
        if not reason or len(reason) > 500:
            raise ValueError("say why the risk is accepted, in at most 500 characters")
        try:
            end = datetime.date.fromisoformat(until)
        except (TypeError, ValueError):
            raise ValueError("until must be a date, YYYY-MM-DD")
        today = datetime.date(*time.gmtime(self.s.clock())[:3])
        if not today < end <= today + datetime.timedelta(days=MAX_ACCEPT_DAYS):
            raise ValueError(f"until must be a future date within {MAX_ACCEPT_DAYS} days")
        until = end.isoformat()
        data = {k: v for k, v in t.items() if not k.startswith("_")}
        data.update(accepted={"by": user, "reason": reason, "until": until})
        data["history"] = t["history"] + [{"at": self.s.clock(), "what": f"risk accepted by {USERS[user]['name']} until {until}"}]
        with self.s.tx():
            self.s.put("ticket", fprint, data, status="accepted", expect_version=t["_version"])
            self.audit.record(user, "finding.accepted", f"ticket:{t['key']}", {"reason": reason, "until": until}, USERS[user]["role"])
            self.jobs.enqueue("ticket.comment", {"key": t["key"], "text": reason}, key=f"comment:{t['key']}:{t['_version']}")

    # ---------------------------------------------------------------- reconciliation
    def run_recon(self, user, day):
        """user is None for the morning schedule."""
        if user is not None:
            self._require(user, "recon.run")
        return self.jobs.enqueue("recon.daily", {"day": day}, key=f"recon:{day}")

    def can_reconcile(self):
        return all(self.adapters[k].status()["mode"] != "off" for k in ("Shop orders", "GA4 Data API"))

    def _recon(self, p):
        orders = self.adapters["Shop orders"].call("orders", day=p["day"])
        ga4 = self.adapters["GA4 Data API"].call("purchases", day=p["day"])
        meta = self.adapters["Meta Insights"].call("purchases", day=p["day"])
        off = [n for n, r in (("Shop orders", orders), ("GA4 Data API", ga4)) if r is None]
        if off:
            raise Permanent(f"not connected: {', '.join(off)}")
        books = {}
        if orders.get("rows") is not None:
            for name, got in (("ga4", ga4), ("meta", meta)):
                if got:
                    books[name] = ledger.reconcile(orders["rows"], got["rows"], name)
        consent = orders["consent_rate"]
        exp_ga4 = orders["count"] * consent
        exp_meta = orders["count"] * orders["meta_match_rate"]
        tol = self.s.setting("recon_tolerance")
        gap_ga4, gap_meta = _gap(ga4["count"], exp_ga4), _gap(meta["count"], exp_meta) if meta else 0.0
        # the problems live that day: the audit at its start and the one at its end
        nights = [r for r in self.s.list("run") if r["night"] == p["day"] or r["previous"] == p["day"]]
        live = set().union(*[r["fingerprints"] for r in nights]) if nights else set()
        open_t = [t for t in self.s.list("ticket") if t["fp"] in live and t["rule"] in ("duplicate_event", "capi_dedup", "missing_event", "consent_leak")]
        flags = []
        if abs(gap_ga4) > tol:
            flags.append({"source": "GA4", "gap": round(gap_ga4, 3), "revenue": round(ga4["revenue"] - orders["revenue"] * consent, 2),
                          "explained_by": [t["key"] for t in open_t if t["step"] == "purchase" and t["rule"] != "capi_dedup"]})
        if abs(gap_meta) > tol:
            flags.append({"source": "Meta", "gap": round(gap_meta, 3), "explained_by": [t["key"] for t in open_t if t["rule"] == "capi_dedup" and t["step"] == "purchase"]})
        rec = {"day": p["day"], "orders": orders["count"], "revenue": orders["revenue"], "ga4": ga4["count"], "ga4_revenue": ga4["revenue"], "meta": meta["count"] if meta else None,
               "expected_ga4": round(exp_ga4, 1), "expected_meta": round(exp_meta, 1), "gap_ga4": round(gap_ga4, 3), "gap_meta": round(gap_meta, 3), "flags": flags,
               "ledger": {k: {x: b[x] for x in ("net", "reported", "causes")} for k, b in books.items()}}
        with self.s.tx():
            self.s.put("recon", p["day"], rec, status="flagged" if flags else "ok")
            if books:
                self.s.put("ledger", p["day"], {"orders": orders["rows"], **books})
        if flags:
            self.notify(f"Reconciliation {p['day']}: " + "; ".join(f"{f['source']} purchases {f['gap']:+.0%} against orders" + (f" (open: {', '.join(f['explained_by'])})" if f["explained_by"] else "") for f in flags),
                        f"notify:recon:{p['day']}")
        return {"flags": len(flags)}

    # ---------------------------------------------------------------- container changes
    def preview(self, user, draft, current=None):
        """What publishing this container would change, on the last audited session."""
        self._require(user, "container.preview")
        current = current or self.adapters["GTM API"].call("live")
        if not current:
            raise ValueError("GTM isn't connected. Send the live container as 'current'.")
        out = self.replay(current, draft)
        self.audit.record(user, "container.previewed", (draft["containerVersion"].get("container") or {}).get("publicId"),
                          {"safe": out["safe"], "introduced": [f["key"] for f in out["introduced"]]}, USERS[user]["role"])
        return out

    def replay(self, current, draft):
        sessions = self.s.get("session", "latest")
        if sessions is None:
            raise ValueError("There is no recorded session yet. Run an audit first.")
        sessions = {k: v for k, v in sessions.items() if not k.startswith("_")}
        try:
            return preview(current, draft, sessions, self.plan(), self.server_events)
        except (KeyError, TypeError, AttributeError, StopIteration):
            raise ValueError("That is not a GTM container export.")

    def audit_recording(self, user, har):
        """A HAR file from any site. It can hold cookies and tokens, so only the outcome is logged."""
        self._require(user, "recording.audit")
        rep = audit_har(har, self.plan())
        self.audit.record(user, "recording.audited", rep["site"], {"health": rep["health"], "findings": len(rep["findings"])}, USERS[user]["role"])
        return rep

    def learn_plan(self, user, har):
        """A draft plan from a recording of any site. Nothing is saved until someone saves it."""
        self._require(user, "recording.audit")
        return plans.from_recording(har, self.plan())

    # ---------------------------------------------------------------- admin
    def error_action(self, user, job_id, what):
        self._require(user, "errors.manage")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, user)

    def update_setting(self, user, k, v):
        self._require(user, "settings.edit")
        if k not in DEFAULT_SETTINGS:
            raise KeyError(k)
        if not SETTING_CHECKS[k](v):
            raise ValueError(f"{k} can't be {str(v)[:40]!r}")
        with self.s.tx():
            old = self.s.setting(k)
            self.s.set_setting(k, v)
            self.audit.record(user, "setting.changed", f"setting:{k}", {"from": old, "to": v}, USERS[user]["role"])

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]


# ---------------------------------------------------------------- the demo week
DAYS = ["Mon 30 Nov", "Tue 1 Dec", "Wed 2 Dec", "Thu 3 Dec", "Fri 4 Dec", "Sat 5 Dec", "Sun 6 Dec"]


def captures():
    from .report import load_capture
    fixed = load_capture(ROOT / "recordings" / "captures-fixed.json")
    return {"buggy": load_capture(), "fixed": fixed, "regressed": simulate(containers.versions(gtm.load())[42], fixed)}


NIGHTS = {"Mon 30 Nov": "buggy", "Tue 1 Dec": "buggy", "Wed 2 Dec": "fixed", "Thu 3 Dec": "fixed", "Fri 4 Dec": "regressed", "Sat 5 Dec": "fixed", "Sun 6 Dec": "fixed"}
GTM_VERSIONS = [
    {"id": 41, "name": "Consent mode v2 and the audit's fix list", "by": "Kofi Mensah", "published_at": DAY0 + 86400 + 18 * 3600 + 20 * 60},
    {"id": 42, "name": "Black Friday banner tags", "by": "Leo Brandt (agency)", "published_at": DAY0 + 3 * 86400 + 16 * 3600 + 40 * 60},
    {"id": 43, "name": "Roll back to version 41", "by": "Kofi Mensah", "published_at": DAY0 + 4 * 86400 + 9 * 3600 + 30 * 60},
]
_history = containers.versions(gtm.load())
for _v in GTM_VERSIONS:
    _v["changes"] = [containers.describe(d) for d in containers.diff(_history[_v["id"] - 1], _history[_v["id"]])]


def live_version(ts):
    """The container version that was published at a moment of the demo week."""
    return max([40] + [v["id"] for v in GTM_VERSIONS if v["published_at"] <= ts])


def demo_run():
    """One week of nightly audits on the demo shop, with a fake clock. Monday night finds the planted
    bugs and files a ticket per finding; Ines accepts the incomplete bundle item as a known problem.
    Tuesday's browser times out once and retries. Kofi publishes the fixes (GTM version 41) on
    Tuesday evening, so Wednesday's audit closes most tickets. On Thursday afternoon the agency
    publishes version 42 with a second purchase tag; Friday's audit reopens the duplicate purchase
    ticket and names version 42, and the morning reconciliation shows GA4 purchases above orders.
    Kofi rolls back; Saturday's audit closes it again. Roles are refused along the way.
    Versions 41 and 43 were reviewed first; 42 was not, so the release guard reports it within
    minutes and the purchase watch the same evening."""
    from . import capi
    from .platform import logs
    logs.setup()
    clock = [float(DAY0)]
    tick = lambda sec: clock.__setitem__(0, clock[0] + sec)  # noqa: E731
    caps = captures()

    def capture(night, base=None):
        return caps[NIGHTS[night]]

    week = demo_orders.generate(DAY0, live_version)

    def shop(day, **kw):
        rows = [o for o in week["orders"] if o["day"] == DAYS.index(day)]
        share = lambda k: sum(o["consent"].get(k) == "granted" for o in rows) / len(rows)  # noqa: E731
        return {"count": len(rows), "revenue": sum(o["value"] for o in rows) / 100, "consent_rate": share("analytics_storage"), "meta_match_rate": share("ad_storage"), "rows": rows}

    def counted(tool):
        def purchases(day, **kw):
            rows = [{"id": r["id"], "value": r["value"]} for r in week[tool] if r["day"] == DAYS.index(day)]
            return {"count": len(rows), "revenue": sum(r["value"] for r in rows) / 100, "rows": rows}
        return purchases

    adapters = {k: Mock(k) for k in ENV}
    adapters["Browser"] = Mock("Browser", {"capture": capture})
    def live(**kw):
        n = live_version(clock[0])
        return {**_history[n], "containerVersion": {**_history[n]["containerVersion"], "containerVersionId": str(n)}}

    from .demo_orders import sessions

    def visitors(night, base=None):
        every = sessions()["shop" if NIGHTS[night] == "buggy" else "shop-fixed"]
        return {k: simulate(_history[live_version(clock[0])], v) for k, v in every.items() if k != "EEA/accept"}

    at, hits = {o["id"]: o["at"] for o in week["orders"]}, []
    for x in week["ga4"]:
        hits.append(at[ledger._order_of(x["id"], at)])
    adapters["Browser"].responses["visitors"] = visitors
    adapters["GTM API"] = Mock("GTM API", {"versions": lambda **kw: [v for v in GTM_VERSIONS if v["published_at"] <= clock[0]], "live": live})
    adapters["Shop orders"] = Mock("Shop orders", {"orders": shop, "expected": lambda start, end, now: sum(start <= o["at"] < end and o["consent"].get("analytics_storage") == "granted" for o in week["orders"])})
    adapters["GA4 Data API"] = Mock("GA4 Data API", {"purchases": counted("ga4"), "counted": lambda start, end, now: sum(start <= t < end for t in hits)})
    adapters["Meta Insights"] = Mock("Meta Insights", {"purchases": counted("meta")})
    svc = Service(capi.load_server(), Store(clock=lambda: clock[0]), adapters)

    def attempt(fn, *a):
        try:
            return fn(*a)
        except (Forbidden, ValueError, KeyError) as e:
            log.info("refused", extra={"ctx": {"action": fn.__name__, "why": str(e)}})

    def until(ts):
        while clock[0] < ts:
            if (clock[0] - DAY0) % watch.SLOT == 0:  # what the worker does on its clock
                if clock[0] > DAY0:
                    svc.run_watch(clock[0] - watch.SLOT)
            if (clock[0] - DAY0) % 300 == 0 and clock[0] > DAY0 + 3 * 3600:
                svc.changes.poll()
            for when, step in script:
                if clock[0] == when:
                    step()
            svc.jobs.run_due()
            tick(60)
        svc.jobs.run_due()

    moment = lambda day, h, m=0: DAY0 + day * 86400 + h * 3600 + m * 60  # noqa: E731
    defaults = [{"do": "default", "region": k, "analytics_storage": "granted", "ad_storage": "granted"} for k in ("US-CA", "US")] + [{"do": "gpc", "on": True}]
    script = [(moment(1, 11), lambda: svc.changes.propose("kofi", "Consent mode v2 and the audit's fix list", containers.FIXES)),
              (moment(1, 15, 30), lambda: attempt(svc.changes.approve, "kofi", "C-1")),
              (moment(1, 16), lambda: svc.changes.approve("ines", "C-1")),
              (moment(1, 18, 10), lambda: svc.changes.export("kofi", "C-1")),
              (moment(4, 9, 5), lambda: svc.changes.propose("kofi", "Roll back to version 41", None, _history[41], "Version 42 sends every purchase twice.")),
              (moment(4, 9, 20), lambda: svc.changes.approve("ines", "C-2")),
              (moment(4, 14), lambda: svc.changes.propose("kofi", "Banner impressions, without the purchase tag", None, banner, "Asked for by the agency.")),
              (moment(4, 15), lambda: svc.changes.close("ines", "C-3", "The banner tag has no consent check.")),
              (moment(6, 10), lambda: svc.changes.propose("kofi", "Regional consent defaults", defaults, None, "California and the other US states allow analytics until the visitor opts out."))]
    banner = {**_history[42], "containerVersion": {**_history[42]["containerVersion"], "tag": [t for t in _history[42]["containerVersion"]["tag"] if t["tagId"] != "20"]}}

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

