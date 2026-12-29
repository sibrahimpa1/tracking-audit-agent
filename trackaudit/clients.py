"""Clients for the real services, standard library only (Google sign-in needs `google-auth`).

Each one answers the same operations as its mock and takes `send`, so tests run them against a fake
transport. They ask for read access wherever the service offers it."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .platform.adapters import Adapter
from .platform.jobs import Permanent

MAX_REPLY = 50 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # a redirect would carry the token to another host
        return None


def http(method: str, url: str, headers: dict, body: bytes | None = None, timeout: int = 30):
    """(status, body). A refusal that a retry can't change raises Permanent."""
    if not url.startswith("https://"):
        raise Permanent("only https addresses")
    req = urllib.request.Request(url, body, headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:  # noqa: S310
            return r.status, r.read(MAX_REPLY)
    except urllib.error.HTTPError as e:
        text = e.read(300).decode("utf-8", "replace")
        if e.code in (408, 425, 429) or e.code >= 500:
            raise ConnectionError(f"HTTP {e.code}")
        raise Permanent(f"HTTP {e.code}: {text}")
    except urllib.error.URLError as e:
        raise ConnectionError(str(e.reason))


class Client(Adapter):
    mode = "live"

    def __init__(self, send=http):
        self.send, self.count = send, 0

    def call(self, op, **kw):
        fn = getattr(self, f"do_{op}", None)
        if fn is None:
            return None  # the caller treats it as not connected for this operation
        self.count += 1
        return fn(**kw)

    def json(self, method, url, headers, body=None):
        _, raw = self.send(method, url, {"Accept": "application/json", **({"Content-Type": "application/json"} if body is not None else {}), **headers}, None if body is None else json.dumps(body).encode())
        return json.loads(raw) if raw else {}

    def status(self):
        return {"name": self.name, "mode": "live", "configured": True, "calls": self.count}


def google_token(scope: str):
    """A function that returns a fresh token for the service account in GOOGLE_APPLICATION_CREDENTIALS."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    creds = service_account.Credentials.from_service_account_file(os.environ["GOOGLE_APPLICATION_CREDENTIALS"], scopes=[scope])

    def token():
        if not creds.valid:
            creds.refresh(Request())
        return creds.token
    return token


UPPER = {"tagFiringOption", "consentStatus"}


def as_export(x, inside=False):
    """The Tag Manager API writes oncePerEvent where an export file has ONCE_PER_EVENT."""
    up = lambda s: re.sub(r"(?<=[a-z])(?=[A-Z])", "_", s).upper()  # noqa: E731
    if isinstance(x, list):
        return [as_export(v, inside) for v in x]
    if not isinstance(x, dict):
        return x
    return {k: up(v) if isinstance(v, str) and (k in UPPER or (k == "type" and inside)) else as_export(v, True) for k, v in x.items()}


class Gtm(Client):
    name, SCOPE = "GTM API", "https://www.googleapis.com/auth/tagmanager.readonly"

    def __init__(self, account, container, token, send=http):
        super().__init__(send)
        if not (str(account).isdigit() and str(container).isdigit()):
            raise RuntimeError("GTM_ACCOUNT_ID and GTM_CONTAINER_ID are the numbers from the GTM address")
        self.url, self.token = f"https://tagmanager.googleapis.com/tagmanager/v2/accounts/{account}/containers/{container}", token

    def do_live(self):
        v = self.json("GET", f"{self.url}/versions:live", {"Authorization": f"Bearer {self.token()}"})
        for kind in ("tag", "variable"):  # their type is a template name, not an enum
            v[kind] = [as_export(t) for t in v.get(kind, [])]
        v["trigger"] = [{**as_export(t), "type": as_export({"type": t["type"]}, True)["type"]} for t in v.get("trigger", [])]
        return {"exportFormatVersion": 2, "containerVersion": v}


class Ga4(Client):
    name, SCOPE = "GA4 Data API", "https://www.googleapis.com/auth/analytics.readonly"
    PAGE = 100_000

    def __init__(self, prop, token, send=http):
        super().__init__(send)
        if not str(prop).isdigit():
            raise RuntimeError("GA4_PROPERTY_ID is the property number, not the G- ID")
        self.url, self.token = f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}", token

    def _report(self, kind, body):
        return self.json("POST", f"{self.url}:{kind}", {"Authorization": f"Bearer {self.token()}"}, body)

    def do_purchases(self, day):
        only = {"filter": {"fieldName": "eventName", "stringFilter": {"matchType": "EXACT", "value": "purchase"}}}
        rows, offset = [], 0
        while True:
            r = self._report("runReport", {"dateRanges": [{"startDate": day, "endDate": day}], "dimensions": [{"name": "transactionId"}],
                                           "metrics": [{"name": "eventCount"}, {"name": "purchaseRevenue"}], "dimensionFilter": only, "limit": self.PAGE, "offset": offset})
            for x in r.get("rows", []):
                n, cents = int(x["metricValues"][0]["value"]), round(float(x["metricValues"][1]["value"]) * 100)
                each = cents // n if n else 0
                rows += [{"id": x["dimensionValues"][0]["value"], "value": each + (cents - each * n if i == 0 else 0)} for i in range(n)]
            offset += self.PAGE
            if offset >= int(r.get("rowCount", 0)):
                return {"count": len(rows), "revenue": sum(r["value"] for r in rows) / 100, "rows": rows}

    def do_counted(self, start, end, now):
        """Purchases in the last half hour. The realtime report reaches back 29 minutes on a standard property."""
        ago = lambda t: max(0, min(29, int((now - t) // 60)))  # noqa: E731
        if now - start > 1860:
            return None  # too late to ask
        r = self._report("runRealtimeReport", {"dimensions": [{"name": "eventName"}], "metrics": [{"name": "eventCount"}],
                                               "minuteRanges": [{"startMinutesAgo": ago(start), "endMinutesAgo": ago(end)}]})
        return sum(int(x["metricValues"][0]["value"]) for x in r.get("rows", []) if x["dimensionValues"][0]["value"] == "purchase")


class Shop(Client):
    """GET {SHOP_API_URL}?from=<unix>&to=<unix> returns {"orders": [{id, at, value, region, consent, gpc, refunded, client_id}]},
    value in cents. A few lines in front of any shop system produce it."""
    name = "Shop orders"

    def __init__(self, url, token, send=http):
        super().__init__(send)
        self.url, self.token = url, token

    def _orders(self, start, end):
        got = self.json("GET", f"{self.url}?{urllib.parse.urlencode({'from': int(start), 'to': int(end)})}", {"Authorization": f"Bearer {self.token}"}).get("orders")
        if not isinstance(got, list):
            raise Permanent("the shop's answer has no orders")
        out = []
        for o in got:
            try:
                ok = isinstance(o["value"], int) and not isinstance(o["value"], bool) and isinstance(o.get("consent", {}), dict)
                row = {"id": str(o["id"]), "at": float(o["at"]), "value": o["value"], "region": str(o.get("region") or "EEA"), "consent": o.get("consent", {}), "gpc": o.get("gpc") is True,
                       "refunded": o.get("refunded") is True, "client_id": str(o.get("client_id") or ""), "choice": ""}
            except (KeyError, TypeError, ValueError):
                ok = False
            if not ok:
                raise Permanent("an order needs id, at and value in cents")
            if start <= row["at"] < end:
                out.append(row)
        return out

    def do_orders(self, day):
        import calendar
        import datetime
        start = calendar.timegm(datetime.date.fromisoformat(day).timetuple())
        rows = self._orders(start, start + 86400)
        share = lambda k: sum(o["consent"].get(k) == "granted" for o in rows) / len(rows) if rows else 0  # noqa: E731
        return {"count": len(rows), "revenue": sum(o["value"] for o in rows) / 100, "consent_rate": share("analytics_storage"), "meta_match_rate": share("ad_storage"), "rows": rows}

    def do_expected(self, start, end, now=None):
        """Orders GA4 should have seen: the buyer allowed analytics."""
        return sum(o["consent"].get("analytics_storage") == "granted" for o in self._orders(start, end))


class Jira(Client):
    name = "Jira"

    def __init__(self, url, email, token, project, send=http):
        super().__init__(send)
        if not url.startswith("https://"):
            raise RuntimeError("JIRA_URL must be an https address")
        self.url, self.project = url.rstrip("/"), project
        self.auth = {"Authorization": "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()}

    def do_create(self, key, summary, ref, description=""):
        """ref becomes a label, so a retry after a lost answer finds the issue instead of filing it twice."""
        label = "tally-" + hashlib.sha256(ref.encode()).hexdigest()[:16]
        q = urllib.parse.urlencode({"jql": f'project = "{self.project}" AND labels = "{label}"', "fields": "key", "maxResults": 1})
        found = self.json("GET", f"{self.url}/rest/api/3/search/jql?{q}", self.auth).get("issues") or []
        if found:
            return {"key": found[0]["key"]}
        made = self.json("POST", f"{self.url}/rest/api/2/issue", self.auth, {"fields": {"project": {"key": self.project}, "summary": summary[:250], "description": description[:5000],
                                                                                          "issuetype": {"name": os.environ.get("JIRA_ISSUE_TYPE", "Task")}, "labels": ["tally", label]}})
        return {"key": made["key"]}

    def do_transition(self, key, to):
        at = f"{self.url}/rest/api/2/issue/{urllib.parse.quote(key, safe='')}/transitions"
        done = to == "Done"
        for t in self.json("GET", at, self.auth).get("transitions", []):
            if ((t.get("to") or {}).get("statusCategory") or {}).get("key") == ("done" if done else "new"):
                self.json("POST", at, self.auth, {"transition": {"id": t["id"]}})
                return {"ok": True}
        raise Permanent(f"{key} has no transition to {'a done' if done else 'an open'} status")

    def do_comment(self, key, text):
        self.json("POST", f"{self.url}/rest/api/2/issue/{urllib.parse.quote(key, safe='')}/comment", self.auth, {"body": text[:5000]})
        return {"ok": True}


class Slack(Client):
    name = "Slack"

    def __init__(self, url, send=http):
        super().__init__(send)
        if not url.startswith("https://"):
            raise RuntimeError("SLACK_WEBHOOK_URL must be an https address")
        self.url = url

    def do_send(self, text, channel=None):
        self.send("POST", self.url, {"Content-Type": "application/json"}, json.dumps({"text": text}).encode())
        return {"ok": True}


def sign(secret: str, at: int, body: bytes) -> str:
    return f"t={at},v1=" + hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()


def signed_by(secret: str, header: str, body: bytes, now: float, tolerance: int = 300) -> bool:
    """Whether a webhook carries a fresh signature made with our secret."""
    m = re.fullmatch(r"t=(\d{1,12}),v1=([0-9a-f]{64})", header or "")
    return bool(m) and abs(now - int(m.group(1))) <= tolerance and hmac.compare_digest(sign(secret, int(m.group(1)), body), header)


class Webhook(Client):
    name = "Webhook"

    def __init__(self, url, secret, send=http, clock=None):
        import time
        super().__init__(send)
        if not url.startswith("https://") or len(secret) < 16:
            raise RuntimeError("TALLY_WEBHOOK_URL must be https and TALLY_WEBHOOK_SECRET at least 16 characters")
        self.url, self.secret, self.clock = url, secret, clock or time.time

    def do_post(self, event):
        body = json.dumps(event, sort_keys=True, ensure_ascii=False).encode()
        self.send("POST", self.url, {"Content-Type": "application/json", "Tally-Event": event["id"], "Tally-Signature": sign(self.secret, int(self.clock()), body)}, body)
        return {"ok": True}
