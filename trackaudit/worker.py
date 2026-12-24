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
import urllib.request

from .platform.adapters import Adapter, Mock, Off
from .platform.store import Store
from .service import ENV, Service

log = logging.getLogger("trackaudit.worker")


class SlackWebhook(Adapter):
    name = "Slack"

    def __init__(self, url: str):
        if not url.startswith("https://"):
            raise RuntimeError("SLACK_WEBHOOK_URL must be an https address")
        self.url, self.count = url, 0

    def call(self, op, **kw):
        req = urllib.request.Request(self.url, json.dumps({"text": kw["text"]}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10):  # noqa: S310 - https only, set by the operator
            self.count += 1
        return {"ok": True}

    def status(self):
        return {"name": self.name, "mode": "live", "configured": True, "calls": self.count}


def allowed_bases() -> list:
    raw = [os.environ.get("SHOP_BASE", ""), *os.environ.get("TALLY_ALLOWED_BASES", "").split(",")]
    return [b.strip().rstrip("/") + "/" for b in raw if b.strip()]


def build_service() -> Service:
    """The live service. The browser and Slack are connected here; the other integrations report
    themselves as off until a client is plugged in, and the features that need them say so."""
    from .walker import capture
    bases = allowed_bases()

    def run(base=None, night=None):
        if not (base or bases):
            raise ValueError("Set SHOP_BASE to the shop to audit.")
        return capture(base or bases[0])

    adapters = {k: Off(k) for k in ENV}
    adapters["Browser"] = Mock("Browser", {"capture": run}, mode="live")
    if os.environ.get("SLACK_WEBHOOK_URL"):
        adapters["Slack"] = SlackWebhook(os.environ["SLACK_WEBHOOK_URL"])
    log_path = os.environ.get("CAPI_LOG")
    return Service(json.loads(open(log_path).read())["events"] if log_path else None,
                   Store(os.environ.get("TRACKAUDIT_DB", "var/service.db")), adapters, allowed_bases=bases)


def tick(svc: Service) -> list:
    """Queue what the clock says is due (one job per day, by idempotency key), then run it."""
    now = svc.s.clock()
    day = lambda ts: time.strftime("%Y-%m-%d", time.gmtime(ts))  # noqa: E731
    hour = time.gmtime(now).tm_hour
    if hour >= svc.s.setting("audit_hour"):
        svc.run_audit(None, day(now))
    if hour >= svc.s.setting("recon_hour") and svc.can_reconcile():
        svc.run_recon(None, day(now - 86400))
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
