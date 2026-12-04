"""The service API (FastAPI). X-User stands in for your SSO.

    pip install "fastapi<0.130" "uvicorn<0.40"
    TRACKAUDIT_SERVICE=1 SHOP_BASE=https://your-shop.example/ TRACKAUDIT_DB=var/service.db uvicorn trackaudit.api:app --port 8000

    POST /api/audits/run {night}                 audit now (the nightly schedule calls the same job)
    GET  /api/runs                               every audit with what is new, gone and the GTM versions between
    GET  /api/tickets                            one per finding, with its history
    POST /api/tickets/{fingerprint}/accept       accept a known problem {reason, until}
    POST /api/recon/run {day}, GET /api/recon    orders against GA4 and Meta purchases
    GET  /api/jobs, /api/errors, /api/audit, /api/logs, /api/health
    POST /api/errors/{job}/retry|drop, PUT /api/settings/{key}, POST /api/worker/run
"""
from __future__ import annotations

import os

try:
    from fastapi import Body, FastAPI, Header, HTTPException
except ImportError:  # pragma: no cover
    FastAPI = None

from .platform.auth import Forbidden
from .service import Service


def make_app(svc):
    from .platform.logs import RECENT

    app = FastAPI(title="Tally", version="2.0")

    def guard(fn, *a):
        try:
            return fn(*a)
        except Forbidden as e:
            raise HTTPException(403, str(e))
        except KeyError:
            raise HTTPException(404, "Not found.")
        except ValueError as e:
            raise HTTPException(409, str(e))

    def read(who):
        guard(svc.roles.require, who, "read")

    @app.post("/api/audits/run", status_code=202)
    def run(body: dict = Body(...), x_user: str = Header(...)):
        return guard(svc.run_audit, x_user, body["night"], body.get("base"))

    @app.get("/api/runs")
    def runs(x_user: str = Header(...)):
        read(x_user)
        return svc.s.list("run", limit=1000)

    @app.get("/api/tickets")
    def tickets(x_user: str = Header(...)):
        read(x_user)
        return svc.s.list("ticket", limit=1000)

    @app.post("/api/tickets/{fprint}/accept")
    def accept(fprint: str, body: dict = Body(...), x_user: str = Header(...)):
        guard(svc.accept, x_user, fprint, body.get("reason", ""), body.get("until"))
        return svc.s.get("ticket", fprint)

    @app.post("/api/recon/run", status_code=202)
    def recon_run(body: dict = Body(...), x_user: str = Header(...)):
        return guard(svc.run_recon, x_user, body["day"])

    @app.get("/api/recon")
    def recon(x_user: str = Header(...)):
        read(x_user)
        return svc.s.list("recon", limit=1000)

    @app.post("/api/worker/run")
    def worker(x_user: str = Header(...)):
        read(x_user)
        return svc.jobs.run_due()

    @app.get("/api/jobs")
    def jobs(x_user: str = Header(...)):
        read(x_user)
        return svc.jobs.list(limit=200)

    @app.get("/api/errors")
    def errors(x_user: str = Header(...)):
        read(x_user)
        return svc.jobs.list("dead")

    @app.post("/api/errors/{job_id}/{what}")
    def error_action(job_id: int, what: str, x_user: str = Header(...)):
        if what not in ("retry", "drop"):
            raise HTTPException(404, "Use retry or drop.")
        guard(svc.error_action, x_user, job_id, what)
        return svc.jobs.get(job_id)

    @app.put("/api/settings/{k}")
    def setting(k: str, body: dict = Body(...), x_user: str = Header(...)):
        guard(svc.update_setting, x_user, k, body.get("value"))
        return {"key": k, "value": svc.s.setting(k)}

    @app.get("/api/audit")
    def audit(x_user: str = Header(...)):
        read(x_user)
        return {"entries": svc.audit.entries(limit=200), "verify": svc.audit.verify()}

    @app.get("/api/logs")
    def logs(x_user: str = Header(...)):
        read(x_user)
        return list(RECENT)

    @app.get("/api/health")
    def health():
        return {"ok": True, "jobs": svc.jobs.counts(), "audit": svc.audit.verify(), "integrations": svc.integrations()}

    return app


def _service():
    from . import capi
    from .platform.adapters import Mock
    from .platform.logs import setup
    from .platform.store import Store
    from .service import ENV
    from .walker import capture
    setup()
    os.makedirs("var", exist_ok=True)
    adapters = {k: Mock(k) for k in ENV}
    adapters["Browser"] = Mock("Browser", {"capture": lambda base=None, **kw: capture(base or os.environ.get("SHOP_BASE"))})
    return make_app(Service(capi.load_server(), Store(os.environ.get("TRACKAUDIT_DB", "var/service.db")), adapters))


app = _service() if FastAPI and os.environ.get("TRACKAUDIT_SERVICE") == "1" else None
