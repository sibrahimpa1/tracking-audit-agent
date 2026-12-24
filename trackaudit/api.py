"""The service API (FastAPI).

    TRACKAUDIT_SERVICE=1 SHOP_BASE=https://your-shop.example/ uvicorn trackaudit.api:app --port 8000

Callers send `Authorization: Bearer <token>`. TALLY_TOKENS holds `user:sha256-of-token` pairs, so the
tokens themselves are not in the environment (`python -m trackaudit token ines` makes one). Only for
local use, TALLY_DEV_AUTH=1 accepts a plain X-User header instead.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
from typing import Optional

try:
    from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
    from fastapi.responses import JSONResponse, Response
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover
    FastAPI, BaseModel = None, object

    def Field(*a, **k):
        return None

from . import ledger
from .platform.auth import Forbidden
from .platform.store import Conflict
from .service import Service

log = logging.getLogger("trackaudit.api")
MAX_BODY = 64 * 1024
LABEL = r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$"


class AuditIn(BaseModel):
    night: str = Field(pattern=LABEL)
    base: Optional[str] = Field(default=None, max_length=300)


class AcceptIn(BaseModel):
    reason: str = Field(max_length=500)
    until: str = Field(max_length=10)


class PreviewIn(BaseModel):
    container: dict
    current: Optional[dict] = None


class DayIn(BaseModel):
    day: str = Field(pattern=LABEL)


class SettingIn(BaseModel):
    value: object = None


class BodyLimit:
    """Refuses a body over the limit while it is still arriving, whatever Content-Length says."""

    def __init__(self, app, limit=MAX_BODY, larger=None):
        self.app, self.limit, self.larger = app, limit, larger or {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.larger.get(scope["path"], self.limit)
        body, more = bytearray(), True
        while more:
            m = await receive()
            if m["type"] != "http.request":
                return
            body += m.get("body", b"")
            more = m.get("more_body", False)
            if len(body) > limit:
                return await JSONResponse({"detail": "Request body too large."}, 413)(scope, receive, send)
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}
        await self.app(scope, replay, send)


def parse_tokens(raw: str) -> dict:
    """'ines:<sha256>,ravi:<sha256>' -> {sha256: user}"""
    out = {}
    for pair in filter(None, (p.strip() for p in raw.split(","))):
        user, _, digest = pair.partition(":")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise RuntimeError(f"TALLY_TOKENS: {user!r} needs a sha256 hex digest")
        out[digest] = user
    return out


def make_app(svc, tokens=None, dev_auth=False):
    from .platform.logs import RECENT

    tokens = tokens or {}
    app = FastAPI(title="Tally", version="3.0")
    app.add_middleware(BodyLimit, larger={"/api/preview": 5 * 1024 * 1024, "/api/har": 25 * 1024 * 1024})

    @app.middleware("http")
    async def headers(request: Request, call_next):
        r = await call_next(request)
        r.headers.update({"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "Cache-Control": "no-store"})
        if request.url.path not in ("/docs", "/redoc"):
            r.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return r

    @app.exception_handler(Exception)
    async def crashed(request: Request, e: Exception):
        log.error("request failed", exc_info=e, extra={"ctx": {"path": request.url.path}})
        return JSONResponse({"detail": "Something went wrong."}, 500)

    def who(authorization: str = Header(default=""), x_user: str = Header(default="")) -> str:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            digest, user = hashlib.sha256(token.strip().encode()).hexdigest(), None
            for known, name in tokens.items():  # look at every token, so timing says nothing
                if hmac.compare_digest(known, digest):
                    user = name
            if user:
                return user
        elif dev_auth and x_user:
            return x_user
        raise HTTPException(401, "Sign in.", headers={"WWW-Authenticate": "Bearer"})

    def guard(fn, *a):
        try:
            return fn(*a)
        except Forbidden as e:
            raise HTTPException(403, str(e))
        except KeyError:
            raise HTTPException(404, "Not found.")
        except Conflict:
            raise HTTPException(409, "Someone changed this first. Load it again.")
        except ValueError as e:
            raise HTTPException(409, str(e))

    def reader(user: str = Depends(who)) -> str:
        guard(svc.roles.require, user, "read")
        return user

    @app.post("/api/audits/run", status_code=202)
    def run(body: AuditIn, user: str = Depends(who)):
        return guard(svc.run_audit, user, body.night, body.base)

    @app.get("/api/runs")
    def runs(user: str = Depends(reader)):
        return svc.s.list("run")

    @app.get("/api/tickets")
    def tickets(user: str = Depends(reader)):
        return svc.s.list("ticket")

    @app.post("/api/tickets/{fprint:path}/accept")
    def accept(fprint: str, body: AcceptIn, user: str = Depends(who)):
        guard(svc.accept, user, fprint, body.reason, body.until)
        return svc.s.get("ticket", fprint)

    @app.post("/api/recon/run", status_code=202)
    def recon_run(body: DayIn, user: str = Depends(who)):
        return guard(svc.run_recon, user, body.day)

    @app.get("/api/recon")
    def recon(user: str = Depends(reader)):
        return svc.s.list("recon")

    def book(day: str) -> dict:
        b = svc.s.get("ledger", day)
        if b is None:
            raise HTTPException(404, "That day has not been reconciled order by order.")
        return b

    @app.get("/api/ledger/{day}")
    def ledger_day(day: str, user: str = Depends(reader)):
        b = book(day)
        return {k: {x: b[k][x] for x in ("net", "reported", "causes", "unknown")} for k in ("ga4", "meta")}

    @app.get("/api/ledger/{day}/orders.csv")
    def ledger_csv(day: str, user: str = Depends(reader)):
        b = book(day)
        return Response(ledger.orders_csv(b["orders"], b["ga4"], b["meta"]), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="orders.csv"'})

    @app.get("/api/ledger/{day}/refunds")
    def ledger_refunds(day: str, user: str = Depends(who)):
        guard(svc.roles.require, user, "recon.run")
        b = book(day)
        return ledger.refund_events(b["orders"], b["ga4"])

    @app.post("/api/preview")
    def preview(body: PreviewIn, user: str = Depends(who)):
        return guard(svc.preview, user, body.container, body.current)

    @app.post("/api/har")
    def har(body: dict, user: str = Depends(who)):
        return guard(svc.audit_recording, user, body)

    @app.post("/api/worker/run")
    def worker(user: str = Depends(who)):
        guard(svc.roles.require, user, "worker.run")
        return svc.jobs.run_due()

    @app.get("/api/jobs")
    def jobs(user: str = Depends(reader)):
        return svc.jobs.list(limit=200)

    @app.get("/api/errors")
    def errors(user: str = Depends(reader)):
        return svc.jobs.list("dead")

    @app.post("/api/errors/{job_id}/{what}")
    def error_action(what: str, job_id: int = Path(ge=1, le=2**63 - 1), user: str = Depends(who)):
        if what not in ("retry", "drop"):
            raise HTTPException(404, "Use retry or drop.")
        guard(svc.error_action, user, job_id, what)
        return svc.jobs.get(job_id)

    @app.put("/api/settings/{k}")
    def setting(k: str, body: SettingIn, user: str = Depends(who)):
        guard(svc.update_setting, user, k, body.value)
        return {"key": k, "value": svc.s.setting(k)}

    @app.get("/api/audit")
    def audit(user: str = Depends(reader)):
        return {"entries": svc.audit.entries(limit=200), "verify": svc.audit.verify()}

    @app.get("/api/logs")
    def logs(user: str = Depends(reader)):
        return list(RECENT)

    @app.get("/api/health")
    def health(user: str = Depends(reader)):
        return {"ok": True, "jobs": svc.jobs.counts(), "audit": svc.audit.verify(), "integrations": svc.integrations()}

    @app.get("/healthz")
    def alive():
        return {"ok": True}

    @app.get("/readyz")
    def ready():
        try:
            svc.s.x("SELECT 1 FROM jobs LIMIT 1").fetchone()
        except Exception:  # noqa: BLE001
            raise HTTPException(503, "The database is not available.")
        return {"ok": True}

    return app


def _app():
    from .platform.logs import setup
    from .worker import build_service
    setup()
    tokens, dev = parse_tokens(os.environ.get("TALLY_TOKENS", "")), os.environ.get("TALLY_DEV_AUTH") == "1"
    if not tokens and not dev:
        raise RuntimeError("Set TALLY_TOKENS (python -m trackaudit token <user>), or TALLY_DEV_AUTH=1 on your own machine.")
    return make_app(build_service(), tokens, dev)


app = _app() if FastAPI and os.environ.get("TRACKAUDIT_SERVICE") == "1" else None
