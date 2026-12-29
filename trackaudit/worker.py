"""The worker process: queues the nightly audit and the morning reconciliation, and runs due jobs.

    SHOP_BASE=https://your-shop.example/ python -m trackaudit.worker

It shares the database with the API. SIGTERM lets the running job finish, then stops.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time

from . import clients, watch
from .clients import Client
from .platform.adapters import Off
from .platform.jobs import Permanent
from .platform.store import Store
from .service import ENV, Service
from .sitewalk import as_traffic, check_config, walk

log = logging.getLogger("trackaudit.worker")


class Browser(Client):
    """Records the shop: with the funnel in TALLY_FUNNEL on any site, or the demo shop's own pages at SHOP_BASE."""
    name = "Browser"

    def __init__(self, bases, funnel=None):
        super().__init__()
        self.bases, self.funnel = bases, funnel
        if funnel:
            check_config(funnel)

    def do_capture(self, base=None, night=None):
        if self.funnel and not base:
            return as_traffic(walk(self.funnel))
        if not (base or self.bases):
            raise ValueError("Set TALLY_FUNNEL or SHOP_BASE to the shop to audit.")
        from .walker import capture
        return capture(base or self.bases[0])

    def do_visitors(self, base=None, night=None):
        if self.funnel and not base:
            return {"EEA/reject": as_traffic(walk(self.funnel, choice="reject"), "reject")} if self.funnel.get("consent", {}).get("reject") else None
        from .consent import scenarios
        from .walker import capture
        return {f"{r}/{c}": capture(base or self.bases[0], region=r, choice=c) for r, c in scenarios() if (r, c) != ("EEA", "accept")}


GTM_EVERY = 300  # seconds between two looks at the live version


def allowed_bases() -> list:
    raw = [os.environ.get("SHOP_BASE", ""), *os.environ.get("TALLY_ALLOWED_BASES", "").split(",")]
    return [b.strip().rstrip("/") + "/" for b in raw if b.strip()]


def build_service() -> Service:
    """The live service. An integration is connected when its settings are there; the others report
    themselves as off, and the features that need them say so."""
    env, have = os.environ.get, lambda *names: all(os.environ.get(n) for n in names)
    bases = allowed_bases()
    adapters = {k: Off(k) for k in ENV}
    adapters["Browser"] = Browser(bases, json.loads(open(env("TALLY_FUNNEL"), encoding="utf-8").read()) if env("TALLY_FUNNEL") else None)
    if have(*ENV["GTM API"]):
        adapters["GTM API"] = clients.Gtm(env("GTM_ACCOUNT_ID"), env("GTM_CONTAINER_ID"), clients.google_token(clients.Gtm.SCOPE))
    if have(*ENV["GA4 Data API"]):
        adapters["GA4 Data API"] = clients.Ga4(env("GA4_PROPERTY_ID"), clients.google_token(clients.Ga4.SCOPE))
    if have(*ENV["Shop orders"]):
        adapters["Shop orders"] = clients.Shop(env("SHOP_API_URL"), env("SHOP_API_TOKEN"))
    if have(*ENV["Jira"]):
        adapters["Jira"] = clients.Jira(env("JIRA_URL"), env("JIRA_EMAIL"), env("JIRA_TOKEN"), env("JIRA_PROJECT"))
    if have(*ENV["Slack"]):
        adapters["Slack"] = clients.Slack(env("SLACK_WEBHOOK_URL"))
    if have(*ENV["Webhook"]):
        adapters["Webhook"] = clients.Webhook(env("TALLY_WEBHOOK_URL"), env("TALLY_WEBHOOK_SECRET"))
    log_path = env("CAPI_LOG")
    return Service(json.loads(open(log_path, encoding="utf-8").read())["events"] if log_path else None,
                   Store(env("TRACKAUDIT_DB", "var/service.db")), adapters, allowed_bases=bases)


def tick(svc: Service) -> list:
    """Queue what the clock says is due (one job per day, by idempotency key), then run it."""
    now = svc.s.clock()
    day = lambda ts: time.strftime("%Y-%m-%d", time.gmtime(ts))  # noqa: E731
    hour = time.gmtime(now).tm_hour
    if hour >= svc.s.setting("audit_hour"):
        svc.run_audit(None, day(now))
    if hour >= svc.s.setting("recon_hour") and svc.can_reconcile():
        svc.run_recon(None, day(now - 86400))
    if svc.can_watch():  # the half hour that just ended
        svc.run_watch((now // watch.SLOT - 1) * watch.SLOT)
    try:
        if now - getattr(svc, "gtm_seen", 0) >= GTM_EVERY:
            svc.gtm_seen = now
            svc.changes.poll()
    except (OSError, ValueError, KeyError, RuntimeError, Permanent) as e:  # GTM is down or refuses: the audit still runs
        log.warning("GTM could not be read", extra={"ctx": {"error": str(e)[:200]}})
    return svc.jobs.run_due(limit=20)


def main() -> int:
    from .platform.logs import setup
    setup(stream=sys.stdout)
    svc, stop = build_service(), threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    log.info("worker started")
    while not stop.is_set():
        try:
            busy = tick(svc)
        except Exception:  # noqa: BLE001 - a locked database must not end the process
            log.exception("tick failed")
            busy = []
        stop.wait(1 if busy else 20)
    log.info("worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
