"""The service API (FastAPI).

    TRACKAUDIT_SERVICE=1 SHOP_BASE=https://your-shop.example/ uvicorn trackaudit.api:app --port 8000

Callers send `Authorization: Bearer <token>`. TALLY_TOKENS holds `user:sha256-of-token` pairs, so the
tokens themselves are not in the environment (`python -m trackaudit token ines` makes one). Only for
local use, TALLY_DEV_AUTH=1 accepts a plain X-User header instead.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from typing import Optional

try:
    from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import JSONResponse, Response
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover
    FastAPI, BaseModel = None, object

    def Field(*a, **k):
        return None

from . import ledger
from .clients import signed_by
from .platform.auth import Forbidden
from .platform.jobs import Permanent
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


class ChangeIn(BaseModel):
    title: str = Field(max_length=120)
    edits: Optional[list] = None
    container: Optional[dict] = None
    note: str = Field(default="", max_length=500)


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=500)


class PlanIn(BaseModel):
    plan: dict
    version: int = 0
    note: str = Field(default="", max_length=500)


class Limiter:
    """So many requests a minute per caller, refilled evenly. Kept in this process."""

    def __init__(self, per_minute, clock=time.monotonic):
        self.rate, self.clock, self.left, self.lock = per_minute, clock, {}, threading.Lock()

    def take(self, who):
        """0 when the request may go on, otherwise the seconds to wait."""
        now = self.clock()
        with self.lock:
            left, at = self.left.get(who, (self.rate, now))
            left = min(self.rate, left + (now - at) * self.rate / 60)
            if len(self.left) > 10_000:  # forget those who are full again
                self.left = {k: v for k, v in self.left.items() if now - v[1] < 60}
            self.left[who] = (left - 1 if left >= 1 else left, now)
            return 0 if left >= 1 else max(1, round((1 - left) * 60 / self.rate))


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


def make_app(svc, tokens=None, dev_auth=False, hook_secret="", per_minute=240):
    from .platform.logs import RECENT

    tokens, busy, wrong = tokens or {}, Limiter(per_minute), Limiter(20)
    app = FastAPI(title="Tally", version="4.0")
    app.add_middleware(BodyLimit, larger={"/api/preview": 5 * 1024 * 1024, "/api/changes": 5 * 1024 * 1024, "/api/plan": 1024 * 1024, "/api/plan/check": 1024 * 1024, "/api/har": 25 * 1024 * 1024, "/api/plan/learn": 25 * 1024 * 1024})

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

    def wait(seconds):
        if seconds:
            raise HTTPException(429, "Too many requests.", headers={"Retry-After": str(seconds)})

    def who(request: Request, authorization: str = Header(default=""), x_user: str = Header(default="")) -> str:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            digest, user = hashlib.sha256(token.strip().encode()).hexdigest(), None
            for known, name in tokens.items():  # look at every token, so timing says nothing
                if hmac.compare_digest(known, digest):
                    user = name
            if user:
                wait(busy.take(user))
                return user
        elif dev_auth and x_user:
            wait(busy.take(x_user))
            return x_user
        wait(wrong.take(request.client.host if request.client else ""))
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
        except (ConnectionError, Permanent) as e:
            log.warning("a connected service failed", extra={"ctx": {"error": str(e)[:200]}})
            raise HTTPException(502, "A connected service did not answer.")

    def reader(user: str = Depends(who)) -> str:
        guard(svc.roles.require, user, "read")
        return user

    @app.post("/api/audits/run", status_code=202)
    def run(body: AuditIn, user: str = Depends(who)):
        return guard(svc.run_audit, user, body.night, body.base)

    def listed(collection, response, status, q, limit, offset):
        """One page as a list; the total is in X-Total-Count."""
        page = svc.s.page(collection, status, q, limit, offset)
        response.headers["X-Total-Count"] = str(page["total"])
        return page["items"]

    Status, Q = Query(default=None, max_length=30), Query(default="", max_length=80)
    Limit, Offset = Query(default=50, ge=1, le=200), Query(default=0, ge=0, le=10**9)

    @app.get("/api/runs")
    def runs(response: Response, status: Optional[str] = Status, q: str = Q, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return listed("run", response, status, q, limit, offset)

    @app.get("/api/tickets")
    def tickets(response: Response, status: Optional[str] = Status, q: str = Q, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return listed("ticket", response, status, q, limit, offset)

    @app.get("/api/tickets.csv")
    def tickets_csv(status: Optional[str] = Status, q: str = Q, user: str = Depends(reader)):
        rows = svc.s.page("ticket", status, q, limit=10_000)["items"]
        cells = [[t["key"], t["_status"], t["severity"], t["fp"], t["title"], t["fix"]] for t in rows]
        return Response(ledger.to_csv([["ticket", "status", "severity", "issue", "title", "fix"], *cells]), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="tickets.csv"'})

    @app.post("/api/tickets/{fprint:path}/accept")
    def accept(fprint: str, body: AcceptIn, user: str = Depends(who)):
        guard(svc.accept, user, fprint, body.reason, body.until)
        return svc.s.get("ticket", fprint)

    @app.post("/api/recon/run", status_code=202)
    def recon_run(body: DayIn, user: str = Depends(who)):
        return guard(svc.run_recon, user, body.day)

    @app.get("/api/recon")
    def recon(response: Response, status: Optional[str] = Status, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return listed("recon", response, status, "", limit, offset)

    @app.get("/api/consent")
    def consent(response: Response, status: Optional[str] = Status, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return listed("consent", response, status, "", limit, offset)

    @app.get("/api/watch")
    def watching(limit: int = Limit, user: str = Depends(reader)):
        slots = svc.s.page("slot", limit=limit)["items"]
        return {"on": svc.can_watch(), "slots": sorted(({k: x[k] for k in ("at", "expected", "counted")} for x in slots), key=lambda x: x["at"]), "incidents": svc.s.page("incident", limit=50)["items"]}

    # ---------------------------------------------------------------- container changes
    brief = lambda c: {k: v for k, v in c.items() if k != "container"}  # noqa: E731

    @app.get("/api/changes")
    def changes(response: Response, status: Optional[str] = Status, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return [brief(c) for c in listed("change", response, status, "", limit, offset)]

    @app.post("/api/changes", status_code=201)
    def propose(body: ChangeIn, user: str = Depends(who)):
        return guard(svc.changes.propose, user, body.title, body.edits, body.container, body.note)

    @app.get("/api/changes/{cid}")
    def change(cid: str, user: str = Depends(reader)):
        return guard(svc.changes.get, cid)

    @app.post("/api/changes/{cid}/approve")
    def approve(cid: str, body: NoteIn, user: str = Depends(who)):
        return guard(svc.changes.approve, user, cid, body.note)

    @app.post("/api/changes/{cid}/close")
    def close(cid: str, body: NoteIn, user: str = Depends(who)):
        return guard(svc.changes.close, user, cid, body.note)

    @app.post("/api/changes/{cid}/replay")
    def refresh(cid: str, user: str = Depends(who)):
        return guard(svc.changes.refresh, user, cid)

    @app.get("/api/changes/{cid}/container.json")
    def exported(cid: str, user: str = Depends(who)):
        return guard(svc.changes.export, user, cid)

    @app.get("/api/releases")
    def releases(response: Response, status: Optional[str] = Status, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return listed("release", response, status, "", limit, offset)

    # ---------------------------------------------------------------- the tracking plan
    @app.get("/api/plan")
    def plan(user: str = Depends(reader)):
        return {"version": svc.plan_version(), "plan": svc.plan()}

    @app.get("/api/plan/versions")
    def plan_versions(response: Response, limit: int = Limit, offset: int = Offset, user: str = Depends(reader)):
        return [{k: v for k, v in x.items() if k != "plan"} for x in listed("plan", response, None, "", limit, offset)]

    @app.post("/api/plan/check")
    def plan_check(body: PlanIn, user: str = Depends(who)):
        return guard(svc.check_plan, user, body.plan)

    @app.put("/api/plan")
    def plan_save(body: PlanIn, user: str = Depends(who)):
        return guard(svc.save_plan, user, body.plan, body.version, body.note)

    @app.post("/api/plan/learn")
    def plan_learn(body: dict, user: str = Depends(who)):
        return guard(svc.learn_plan, user, body)

    # ---------------------------------------------------------------- webhooks from the site or its pipeline
    @app.post("/api/hooks/release", status_code=202)
    async def released(request: Request, tally_signature: str = Header(default="")):
        body = await request.body()
        if not hook_secret or not signed_by(hook_secret, tally_signature, body, svc.s.clock()):
            wait(wrong.take(request.client.host if request.client else ""))
            raise HTTPException(401, "The signature is missing, old or wrong.")
        try:
            event = json.loads(body)
        except ValueError:
            event = None
        if not isinstance(event, dict):
            raise HTTPException(422, "Send a JSON object.")
        return await run_in_threadpool(guard, svc.hook, event)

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
    secret = os.environ.get("TALLY_HOOK_SECRET", "")
    if secret and len(secret) < 16:
        raise RuntimeError("TALLY_HOOK_SECRET needs at least 16 characters.")
    return make_app(build_service(), tokens, dev, secret, int(os.environ.get("TALLY_REQUESTS_PER_MINUTE", "240")))


app = _app() if FastAPI and os.environ.get("TRACKAUDIT_SERVICE") == "1" else None
