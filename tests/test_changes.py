"""Container changes: review by a second person, and the guard that compares what goes live with what was approved."""
import copy
import json

import pytest

from test_service import S, auth, client, drain, fresh
from trackaudit import containers, gtm
from trackaudit.changes import content_hash
from trackaudit.clients import sign
from trackaudit.platform.adapters import Mock
from trackaudit.platform.auth import Forbidden

ALL = containers.versions(gtm.load())


def shop(version=41, visit="fixed"):
    """A service with one audited night and a live container the test can swap."""
    svc, clock = fresh({"a": visit})
    live = {"v": version, "c": ALL[version]}
    svc.adapters["GTM API"] = Mock("GTM API", {"versions": lambda **kw: [], "live": lambda **kw: {**live["c"], "containerVersion": {**live["c"]["containerVersion"], "containerVersionId": str(live["v"])}}})
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.changes.poll()
    drain(svc, clock, 2)
    return svc, clock, live


def publish(svc, clock, live, version, container):
    live.update(v=version, c=container)
    svc.changes.poll()
    drain(svc, clock, 3)
    return svc.s.get("release", str(version))


PAUSE = [{"do": "pause", "tag": "9"}]


def test_the_hash_ignores_what_gtm_rewrites_and_nothing_else():
    for v in ALL:
        c = copy.deepcopy(ALL[v])
        ids = {t["triggerId"]: str(900 + i) for i, t in enumerate(c["containerVersion"]["trigger"])}
        for t in c["containerVersion"]["trigger"]:
            t["triggerId"] = ids[t["triggerId"]]
        for i, t in enumerate(c["containerVersion"]["tag"]):
            t.update(tagId=str(500 + i), fingerprint="x", firingTriggerId=[ids.get(x, x) for x in t.get("firingTriggerId", [])][::-1])
            t.setdefault("tagFiringOption", "ONCE_PER_EVENT")
            t.setdefault("paused", False)
        c["containerVersion"]["tag"].reverse()
        assert content_hash(c) == content_hash(ALL[v]), v
    assert len({content_hash(ALL[v]) for v in (40, 41, 42)}) == 3
    for edit in ([{"do": "pause", "tag": "9"}], [{"do": "gpc", "on": True}], [{"do": "default", "region": "US", "analytics_storage": "granted", "ad_storage": "denied"}]):
        assert content_hash(containers.apply(ALL[41], edit)) != content_hash(ALL[41]), edit


def test_a_change_needs_someone_else_and_goes_live_by_its_content():
    svc, clock, live = shop()
    c = svc.changes.propose("kofi", "Pause the Meta base tag", PAUSE)
    assert c["_status"] == "review" and c["base"] == "41" and c["lines"]
    with pytest.raises(Forbidden):
        svc.changes.approve("kofi", c["id"])
    mine = svc.changes.propose("ines", "Same, by Ines", PAUSE)
    with pytest.raises(ValueError, match="Someone else"):
        svc.changes.approve("ines", mine["id"])
    with pytest.raises(ValueError, match="review"):
        svc.changes.export("kofi", c["id"])
    note = "" if c["effect"]["verdict"] == "safe" else "checked in GTM preview"
    svc.changes.approve("ines", c["id"], note)
    out = svc.changes.export("kofi", c["id"])
    rel = publish(svc, clock, live, 44, out)
    assert rel["_status"] == "approved" and rel["change"] == c["id"] and svc.changes.get(c["id"])["_status"] == "live"
    assert not any("without review" in x.get("text", "") for x in svc.adapters["Slack"].calls)


def test_a_release_nobody_reviewed_is_replayed_and_reported():
    svc, clock, live = shop()
    rel = publish(svc, clock, live, 42, ALL[42])
    assert rel["_status"] == "unapproved" and rel["effect"]["verdict"] == "breaks" and "2 times" in rel["effect"]["introduced"][0]["title"]
    said = [x["text"] for x in svc.adapters["Slack"].calls if "without review" in x.get("text", "")]
    assert len(said) == 1 and "2 times" in said[0]
    assert [x for x in svc.adapters["Webhook"].calls if x["event"]["type"] == "release.unapproved"]
    # looking again changes nothing; going back to the old version is recognised
    assert svc.changes.poll() is None
    back = publish(svc, clock, live, 43, ALL[41])
    assert back["_status"] == "return" and back["returns_to"] == "41"


def test_a_change_under_review_is_not_an_approval():
    svc, clock, live = shop()
    c = svc.changes.propose("kofi", "Pause the Meta base tag", PAUSE)
    rel = publish(svc, clock, live, 44, containers.apply(ALL[41], PAUSE))
    assert rel["_status"] == "unapproved" and rel["change"] == c["id"] and svc.changes.get(c["id"])["_status"] == "review"


def test_what_breaks_cannot_be_approved():
    svc, _, _ = shop()
    c = svc.changes.propose("kofi", "Agency tags", None, ALL[42])
    assert c["effect"]["verdict"] == "breaks"
    with pytest.raises(ValueError, match="breaks"):
        svc.changes.approve("ines", c["id"], "trust me")


def test_an_approval_does_not_outlive_its_base():
    svc, clock, live = shop()
    c = svc.changes.propose("kofi", "Honour GPC", [{"do": "gpc", "on": True}])
    publish(svc, clock, live, 44, containers.apply(ALL[41], PAUSE))
    with pytest.raises(ValueError, match="went live since"):
        svc.changes.approve("ines", c["id"], "ok")
    again = svc.changes.refresh("kofi", c["id"])
    assert again["base"] == "44" and again["_status"] == "review" and again["hash"] != c["hash"]
    svc.changes.approve("ines", c["id"], "ok")
    assert svc.changes.refresh("kofi", c["id"])["_status"] == "review"  # replayed again: needs a new approval


def test_closing_a_change():
    svc, _, _ = shop()
    c = svc.changes.propose("kofi", "Pause the Meta base tag", PAUSE)
    with pytest.raises(ValueError, match="why"):
        svc.changes.close("ines", c["id"])
    assert svc.changes.close("ines", c["id"], "Not in December")["_status"] == "rejected"
    with pytest.raises(ValueError, match="rejected"):
        svc.changes.approve("ines", c["id"], "x")
    d = svc.changes.propose("kofi", "Pause the Meta base tag", PAUSE)
    assert svc.changes.close("kofi", d["id"])["_status"] == "withdrawn"


@pytest.mark.parametrize("title,edits,container", [
    ("", PAUSE, None), ("ok title", None, None), ("ok title", PAUSE, ALL[42]), ("ok title", [{"do": "nope"}], None), ("ok title", "x", None), ("ok title", [None], None),
    ("ok title", [{"do": "pause", "tag": "404"}], None), ("ok title", None, {"containerVersion": 3}), ("ok title", None, {"a": 1}), ("ok title", None, ALL[41])])
def test_a_bad_change_is_refused(title, edits, container):
    svc, _, _ = shop()
    with pytest.raises(ValueError):
        svc.changes.propose("kofi", title, edits, container)
    assert svc.s.list("change") == []


def test_the_demo_week():
    svc = S.demo_run()
    assert {r["version"]: r["_status"] for r in svc.s.list("release")} == {"40": "first", "41": "approved", "42": "unapproved", "43": "approved"}
    late = svc.s.get("release", "42")
    assert late["seen"] - late["at"] <= 300
    incidents = svc.s.list("incident")
    assert [(i["kind"], i["release"], i["_status"]) for i in incidents] == [("over", None, "over"), ("over", "42", "over")]
    assert incidents[1]["seen"] < S.DAY0 + 4 * 86400  # the same evening, before the nightly audit
    assert [len(c["leaks"]) > 0 for c in svc.s.list("consent")] == [True, True, False, False, False, False, False]
    assert set(svc.s.get("session", "latest")) - {"_id", "_status", "_version", "_updated"} >= {"EEA/accept", "EEA/reject"}


# ------------------------------------------------------------------ over the API
def test_changes_over_the_api():
    svc, clock, live = shop()
    c = client(svc)
    r = c.post("/api/changes", json={"title": "Pause the Meta base tag", "edits": PAUSE}, headers=auth("kofi"))
    assert r.status_code == 201 and "container" not in r.json()
    cid = r.json()["id"]
    assert c.post("/api/changes", json={"title": "No rights", "edits": PAUSE}, headers=auth("hana")).status_code == 403
    assert c.post(f"/api/changes/{cid}/approve", json={}, headers=auth("kofi")).status_code == 403
    assert c.get(f"/api/changes/{cid}/container.json", headers=auth("kofi")).status_code == 409
    assert c.post(f"/api/changes/{cid}/approve", json={"note": "checked"}, headers=auth("ines")).json()["_status"] == "approved"
    assert c.get(f"/api/changes/{cid}/container.json", headers=auth("kofi")).json()["containerVersion"]["tag"]
    assert c.get("/api/changes/C-99", headers=auth("ines")).status_code == 404
    assert "container" not in c.get("/api/changes", headers=auth("hana")).json()[0] and c.get("/api/releases", headers=auth("hana")).json()[0]["version"] == "41"

    def down(**kw):
        raise ConnectionError("HTTP 503 secret-host")
    svc.adapters["GTM API"].responses["live"] = down
    r = c.post("/api/changes", json={"title": "While GTM is down", "edits": PAUSE}, headers=auth("kofi"))
    assert r.status_code == 502 and "secret" not in r.text


def test_plan_over_the_api():
    svc, _, _ = shop()
    c = client(svc)
    now = c.get("/api/plan", headers=auth("hana")).json()
    plan = now["plan"]
    del plan["events"]["begin_checkout"]
    r = c.post("/api/plan/check", json={"plan": plan}, headers=auth("ines")).json()
    assert r["changes"] == ["begin_checkout removed"] and any("begin_checkout" in f["title"] for f in r["impact"]["clears"])
    assert c.put("/api/plan", json={"plan": plan, "version": 1}, headers=auth("kofi")).status_code == 403
    assert c.put("/api/plan", json={"plan": plan, "version": 1}, headers=auth("ines")).json()["version"] == 2
    assert c.put("/api/plan", json={"plan": plan, "version": 1}, headers=auth("ines")).status_code == 409
    assert c.put("/api/plan", json={"plan": plan, "version": 2}, headers=auth("ines")).status_code == 409  # nothing changed
    assert [v["version"] for v in c.get("/api/plan/versions", headers=auth("hana")).json()] == [2, 1]
    har = json.loads((S.ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8"))
    assert "purchase" in c.post("/api/plan/learn", json=har, headers=auth("ines")).json()["plan"]["events"]
    svc.adapters["Browser"].responses["capture"] = lambda **kw: S.captures()["fixed"]
    svc.run_audit(None, "b")
    svc.jobs.run_due()
    assert svc.s.get("run", "b")["plan"] == 2 and not any("begin_checkout" in f for f in svc.s.get("run", "b")["fingerprints"])


def test_signed_release_events():
    svc, clock, live = shop()
    secret, c = "s" * 20, client(svc, hook_secret="s" * 20)

    def send(event, at=None, key=secret):
        body = json.dumps(event).encode()
        return c.post("/api/hooks/release", content=body, headers={"Tally-Signature": sign(key, int(at or clock[0]), body)})
    ev = {"id": "deploy-0001", "type": "site.released", "ref": "v2.4.1"}
    svc.adapters["Browser"].responses["capture"] = lambda **kw: S.captures()["regressed"]
    assert send(ev).json()["duplicate"] is False and send(ev).json()["duplicate"] is True
    assert send(ev, key="t" * 20).status_code == 401 and send(ev, at=clock[0] - 900).status_code == 401 and c.post("/api/hooks/release", json=ev).status_code == 401
    assert send({"id": "deploy-0002", "type": "site.released", "ref": "../x"}).status_code == 409 and send([1]).status_code == 422
    drain(svc, clock)
    assert any("v2.4.1" in x.get("text", "") and "regression" in x["text"] for x in svc.adapters["Slack"].calls)
    live.update(v=42, c=ALL[42])
    assert send({"id": "gtm-publish-1", "type": "gtm.published", "ref": "42"}).status_code == 202
    drain(svc, clock, 2)
    assert svc.s.get("release", "42")["_status"] == "unapproved"
    assert client(svc).post("/api/hooks/release", json=ev).status_code == 401  # no secret set: closed


def test_lists_page_filter_and_export():
    svc, clock = fresh({"a": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    c = client(svc)
    r = c.get("/api/tickets?limit=4&offset=8", headers=auth("hana"))
    assert len(r.json()) == 2 and r.headers["X-Total-Count"] == "10"
    assert len(c.get("/api/tickets?q=begin_checkout&status=open", headers=auth("hana")).json()) == 1
    assert c.get("/api/tickets?limit=9999", headers=auth("hana")).status_code == 422
    assert len(c.get("/api/tickets.csv", headers=auth("hana")).text.splitlines()) == 11


def test_too_many_requests():
    svc, _ = fresh({})
    c = client(svc, per_minute=5)
    codes = [c.get("/api/runs", headers=auth("ines")).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[-1] == 429
    r = c.get("/api/runs", headers=auth("ines"))
    assert int(r.headers["Retry-After"]) >= 1 and c.get("/api/runs", headers=auth("hana")).status_code == 200
    assert [c.get("/api/runs", headers={"Authorization": "Bearer guess"}).status_code for _ in range(25)][-1] == 429
