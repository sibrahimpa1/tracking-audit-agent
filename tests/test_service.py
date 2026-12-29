import hashlib

import pytest

from trackaudit import capi
from trackaudit import service as S
from trackaudit.platform.adapters import Mock
from trackaudit.platform.auth import Forbidden
from trackaudit.platform.store import Store


@pytest.fixture(scope="module")
def run():
    return S.demo_run()


def fresh(night_caps):
    caps = S.captures()
    clock = [float(S.DAY0)]
    adapters = {k: Mock(k) for k in S.ENV}
    adapters["Browser"] = Mock("Browser", {"capture": lambda night, **kw: caps[night_caps[night]]})
    adapters["GTM API"] = Mock("GTM API", {"versions": lambda **kw: []})
    svc = S.Service(capi.load_server(), Store(clock=lambda: clock[0]), adapters)
    return svc, clock


def drain(svc, clock, n=30):
    for _ in range(n):
        svc.jobs.run_due()
        clock[0] += 120


def test_first_night_files_one_ticket_per_finding(run):
    mon = run.s.get("run", "Mon 30 Nov")
    assert mon["health"] == 37 and len(mon["fingerprints"]) == 10
    keys = [t["key"] for t in run.s.list("ticket", limit=100)]
    assert len(keys) == len(set(keys)) == 10


def test_a_rerun_files_nothing_twice(run):
    syncs = [j for j in run.jobs.list(limit=500) if j["kind"] == "ticket.sync" and j["payload"]["action"] == "open"]
    assert len(syncs) == 10


def test_tickets_close_only_when_an_audit_no_longer_sees_them(run):
    t = {x["fp"]: x for x in run.s.list("ticket", limit=100)}
    assert t["pii:checkout:add_shipping_info"]["_status"] == "closed"
    assert t["missing_param:cart:begin_checkout"]["_status"] == "open"
    assert "Wed 2 Dec audit no longer sees it" in t["pii:checkout:add_shipping_info"]["history"][-1]["what"]


def test_regression_reopens_and_names_the_gtm_version(run):
    fri = run.s.get("run", "Fri 4 Dec")
    assert fri["new"] == ["duplicate_event:purchase:purchase"]
    assert fri["cause"]["version"] == 42 and "agency" in fri["cause"]["by"]
    dup = run.s.get("ticket", "duplicate_event:purchase:purchase")
    assert [h["what"].split(":")[0] for h in dup["history"]] == ["opened by the Mon 30 Nov audit", "closed", "reopened", "closed"]
    assert run.s.get("run", "Wed 2 Dec")["published"][0]["version"] == 41


def test_accepted_finding_stays_but_does_not_alert(run):
    t = run.s.get("ticket", "item_incomplete:home:view_item_list")
    assert t["_status"] == "accepted" and t["accepted"]["by"] == "ines" and t["accepted"]["until"] == "2027-01-15"
    assert any(e["action"] == "refused" and e["actor"] == "hana" for e in run.audit.entries(limit=500))


def test_reconciliation_flags_the_days_and_links_the_tickets(run):
    rec = {r["day"]: r for r in run.s.list("recon", limit=100)}
    assert [d for d, r in rec.items() if r["flags"]] == ["Mon 30 Nov", "Tue 1 Dec", "Thu 3 Dec", "Fri 4 Dec"]
    dup = run.s.get("ticket", "duplicate_event:purchase:purchase")["key"]
    assert all(dup in r["flags"][0]["explained_by"] for d, r in rec.items() if r["flags"])
    assert rec["Mon 30 Nov"]["flags"][1]["source"] == "Meta"
    assert abs(rec["Wed 2 Dec"]["gap_ga4"]) < 0.02


def test_failures_retry(run):
    retried = {j["kind"]: j["attempts"] for j in run.jobs.list(limit=500) if j["attempts"] > 1}
    assert retried == {"audit.nightly": 2, "ticket.sync": 2}
    assert set(run.jobs.counts()) == {"done"}


def test_audit_chain(run):
    assert run.audit.verify()["ok"]


def test_regression_without_a_gtm_change_still_alerts():
    svc, clock = fresh({"a": "fixed", "b": "regressed"})
    svc.run_audit(None, "a"); drain(svc, clock)
    svc.run_audit(None, "b"); drain(svc, clock)
    b = svc.s.get("run", "b")
    assert b["new"] == ["duplicate_event:purchase:purchase"] and b["cause"] is None
    assert any("Tracking regression on b" in c.get("text", "") for c in svc.adapters["Slack"].calls)


def test_same_night_twice_is_one_job():
    svc, clock = fresh({"a": "fixed"})
    assert not svc.run_audit("kofi", "a")["duplicate"]
    assert svc.run_audit("ines", "a")["duplicate"]


def test_accept_needs_a_reason():
    svc, clock = fresh({"a": "buggy"})
    svc.run_audit(None, "a"); drain(svc, clock)
    with pytest.raises(ValueError):
        svc.accept("ines", "item_incomplete:home:view_item_list", " ", "2027-01-01")


@pytest.mark.parametrize("user,fn,args", [
    ("hana", "run_audit", ("a",)), ("kofi", "accept", ("x", "r", "2027-01-01")), ("hana", "run_recon", ("Mon 30 Nov",)),
    ("ines", "error_action", (1, "retry")), ("kofi", "update_setting", ("recon_tolerance", 0.5)), ("nobody", "run_audit", ("a",)),
])
def test_roles(user, fn, args):
    svc, _ = fresh({})
    with pytest.raises(Forbidden):
        getattr(svc, fn)(user, *args)


TOKENS = {u: f"token-of-{u}" for u in S.USERS}


def client(svc, **kw):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from trackaudit.api import make_app
    return TestClient(make_app(svc, {hashlib.sha256(t.encode()).hexdigest(): u for u, t in TOKENS.items()}, **kw), raise_server_exceptions=False)


def auth(user):
    return {"Authorization": f"Bearer {TOKENS[user]}"}


def test_api():
    svc, clock = fresh({"a": "buggy"})
    c = client(svc)
    assert c.post("/api/audits/run", json={"night": "a"}, headers=auth("hana")).status_code == 403
    assert c.post("/api/audits/run", json={"night": "a"}, headers=auth("ines")).status_code == 202
    drain(svc, clock)
    assert len(c.get("/api/tickets", headers=auth("hana")).json()) == 10
    r = c.post("/api/tickets/item_incomplete:home:view_item_list/accept", json={"reason": "known", "until": "2027-01-01"}, headers=auth("ines"))
    assert r.json()["_status"] == "accepted"
    assert c.post("/api/tickets/nope/accept", json={"reason": "x", "until": "2027-01-01"}, headers=auth("ines")).status_code == 404
    assert c.get("/api/runs", headers=auth("kofi")).json()[0]["health"] == 37
    assert c.get("/api/health", headers=auth("kofi")).json()["audit"]["ok"]


def test_a_reopened_ticket_names_the_new_cause():
    from trackaudit.service import demo_run
    t = demo_run().s.get("ticket", "duplicate_event:purchase:purchase")
    assert "agency copy" in t["fix"] and "old thank-you" not in t["fix"]
