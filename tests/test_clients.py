"""The live clients against a fake transport: what they send, and what they make of the answers."""
import json
import urllib.parse

import pytest

from trackaudit import clients
from trackaudit.changes import content_hash
from trackaudit.platform.jobs import Permanent


class Wire:
    """Answers in turn and remembers every request."""

    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    def __call__(self, method, url, headers, body=None, timeout=30):
        self.seen.append((method, url, headers, json.loads(body) if body else None))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return 200, json.dumps(a).encode()


def test_gtm_reads_the_live_version_as_an_export_file():
    tag = {"name": "GA4", "type": "gaawe", "tagId": "3", "tagFiringOption": "oncePerEvent", "firingTriggerId": ["7"], "consentSettings": {"consentStatus": "notSet"},
           "parameter": [{"type": "template", "key": "eventName", "value": "purchase"}, {"type": "tagReference", "key": "measurementId", "value": "x"}]}
    trigger = {"name": "buy", "triggerId": "7", "type": "customEvent", "customEventFilter": [{"type": "equals", "parameter": [{"type": "template", "key": "arg0", "value": "{{_event}}"}]}]}
    w = Wire({"containerVersionId": "12", "name": "Live", "tag": [tag], "trigger": [trigger], "container": {"publicId": "GTM-X"}})
    got = clients.Gtm("1", "2", lambda: "tok", w).call("live")
    cv = got["containerVersion"]
    assert w.seen[0][:2] == ("GET", "https://tagmanager.googleapis.com/tagmanager/v2/accounts/1/containers/2/versions:live") and w.seen[0][2]["Authorization"] == "Bearer tok"
    assert cv["tag"][0]["type"] == "gaawe" and cv["tag"][0]["parameter"][0]["type"] == "TEMPLATE" and cv["tag"][0]["parameter"][1]["type"] == "TAG_REFERENCE"
    assert cv["tag"][0]["tagFiringOption"] == "ONCE_PER_EVENT" and cv["tag"][0]["consentSettings"]["consentStatus"] == "NOT_SET"
    assert cv["trigger"][0]["type"] == "CUSTOM_EVENT" and cv["trigger"][0]["customEventFilter"][0]["type"] == "EQUALS" and cv["variable"] == []
    assert len(content_hash(got)) == 64
    with pytest.raises(RuntimeError):
        clients.Gtm("../x", "2", None)


def test_ga4_pages_and_splits_repeated_orders():
    row = lambda tx, n, v: {"dimensionValues": [{"value": tx}], "metricValues": [{"value": str(n)}, {"value": v}]}  # noqa: E731
    w = Wire({"rowCount": 3, "rows": [row("A", 1, "10.5"), row("B", 3, "10")]}, {"rowCount": 3, "rows": [row("C", 1, "2")]})
    g = clients.Ga4("99", lambda: "tok", w)
    g.PAGE = 2
    got = g.call("purchases", day="2026-11-30")
    assert got["count"] == 5 and got["revenue"] == 22.5 and [r["value"] for r in got["rows"]] == [1050, 334, 333, 333, 200]
    assert [s[3]["offset"] for s in w.seen] == [0, 2] and w.seen[0][3]["dateRanges"] == [{"startDate": "2026-11-30", "endDate": "2026-11-30"}]


def test_ga4_counts_the_last_half_hour_or_says_it_cannot():
    w = Wire({"rows": [{"dimensionValues": [{"value": "purchase"}], "metricValues": [{"value": "4"}]}, {"dimensionValues": [{"value": "page_view"}], "metricValues": [{"value": "90"}]}]}, {})
    g = clients.Ga4("99", lambda: "tok", w)
    assert g.call("counted", start=0, end=1800, now=1805) == 4 and g.call("counted", start=0, end=1800, now=1805) == 0
    assert w.seen[0][3]["minuteRanges"] == [{"startMinutesAgo": 29, "endMinutesAgo": 0}]
    assert g.call("counted", start=0, end=1800, now=4000) is None and len(w.seen) == 2


def test_shop_orders():
    order = {"id": 7, "at": 1000, "value": 4990, "consent": {"analytics_storage": "granted"}}
    w = Wire({"orders": [order, {**order, "id": 8, "consent": {}}, {**order, "id": 9, "at": 9999}]}, {"orders": [{**order, "value": "49.90"}]}, {"oops": 1})
    s = clients.Shop("https://shop.example/tally", "tok", w)
    assert s.call("expected", start=0, end=1800, now=1800) == 1
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(w.seen[0][1]).query) == {"from": ["0"], "to": ["1800"]}
    for _ in range(2):
        with pytest.raises(Permanent):
            s.call("expected", start=0, end=1800, now=1800)


def test_jira_files_once_and_uses_its_own_key():
    w = Wire({"issues": []}, {"key": "WEB-7"}, {"issues": [{"key": "WEB-7"}]},
             {"transitions": [{"id": "11", "to": {"statusCategory": {"key": "indeterminate"}}}, {"id": "31", "to": {"statusCategory": {"key": "done"}}}]}, {}, {"transitions": []})
    j = clients.Jira("https://x.atlassian.net/", "bot@example.com", "t", "WEB", w)
    for _ in range(2):  # the second try stands for a retry after a lost answer
        assert j.call("create", key="FERN-1", summary="s" * 400, ref="dup:purchase", description="d") == {"key": "WEB-7"}
    assert [s[0] for s in w.seen] == ["GET", "POST", "GET"] and len(w.seen[1][3]["fields"]["summary"]) == 250
    j.call("transition", key="WEB-7", to="Done")
    assert w.seen[4][3] == {"transition": {"id": "31"}}
    with pytest.raises(Permanent):
        j.call("transition", key="WEB-7", to="Open")


def test_a_real_tracker_key_is_kept(monkeypatch):
    from test_service import drain, fresh
    svc, clock = fresh({"a": "buggy", "b": "fixed"})
    n = [0]

    def create(**kw):
        n[0] += 1
        return {"key": f"WEB-{n[0]}"}
    svc.adapters["Jira"].responses["create"] = create
    svc.run_audit(None, "a"); drain(svc, clock)
    assert {t["key"][:4] for t in svc.s.list("ticket")} == {"WEB-"}
    svc.run_audit(None, "b"); drain(svc, clock)
    assert {c["key"][:4] for c in svc.adapters["Jira"].calls if c["op"] == "transition"} == {"WEB-"}


def test_webhooks_are_signed_and_checked():
    w = Wire({})
    h = clients.Webhook("https://hooks.example/x", "k" * 16, w, clock=lambda: 1000.0)
    h.call("post", event={"id": "evt_1", "type": "consent.leak"})
    body = json.dumps({"id": "evt_1", "type": "consent.leak"}, sort_keys=True).encode()
    head = w.seen[0][2]["Tally-Signature"]
    assert clients.signed_by("k" * 16, head, body, 1100) and not clients.signed_by("k" * 16, head, body + b" ", 1100)
    assert not clients.signed_by("k" * 16, head, body, 1400) and not clients.signed_by("x" * 16, head, body, 1100)
    for junk in ("", None, "t=1,v1=", "t=9" * 50, "v1=" + "0" * 64):
        assert not clients.signed_by("k" * 16, junk, body, 1000)
    with pytest.raises(RuntimeError):
        clients.Webhook("http://hooks.example/x", "k" * 16)


def test_only_https_and_no_redirects():
    with pytest.raises(Permanent):
        clients.http("GET", "http://example.com/", {})
    assert clients._NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example/") is None


def test_unconnected_operations_answer_nothing():
    assert clients.Slack("https://hooks.slack.com/x", Wire()).call("nope") is None
