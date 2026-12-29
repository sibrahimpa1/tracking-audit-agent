import sqlite3

import pytest

from trackaudit.platform.adapters import Mock
from trackaudit.platform.audit import Audit
from trackaudit.platform.auth import Forbidden, Roles
from trackaudit.platform.jobs import Jobs, Permanent
from trackaudit.platform.store import Conflict, Store


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env():
    c = Clock()
    s = Store(clock=c)
    a = Audit(s)
    return c, s, a, Jobs(s, a, base_delay=10)


def test_records_version_and_conflict(env):
    _, s, _, _ = env
    assert s.put("docs", "a", {"x": 1}, "new") == 1
    assert s.put("docs", "a", {"x": 2}, "ok", expect_version=1) == 2
    with pytest.raises(Conflict):
        s.put("docs", "a", {"x": 3}, "ok", expect_version=1)
    assert s.get("docs", "a")["x"] == 2 and s.counts("docs") == {"ok": 1}


def test_jobs_idempotent_retry_then_dead(env):
    c, s, a, j = env
    m = Mock("crm")
    m.fail_next(5)

    @j.handler("sync")
    def sync(p, job):
        return m.call("upsert", **p)

    first = j.enqueue("sync", {"id": 1}, key="sync:1", max_attempts=3)
    assert j.enqueue("sync", {"id": 1}, key="sync:1")["duplicate"]
    assert j.run_due()[0]["status"] == "retry"
    assert j.run_due() == []          # backoff: not due yet
    c.t += 10
    assert j.run_due()[0]["status"] == "retry"
    c.t += 20
    assert j.run_due()[0]["status"] == "dead"
    assert a.entries()[0]["action"] == "job.dead"
    j.retry(first["id"], "ops")
    m._fail.clear()
    assert j.run_due()[0]["status"] == "done"
    assert j.get(first["id"])["result"]["op"] == "upsert"


def test_permanent_errors_skip_retries(env):
    _, _, _, j = env

    @j.handler("bad")
    def bad(p, job):
        raise Permanent("invalid input")

    j.enqueue("bad", {})
    assert j.run_due()[0]["status"] == "dead"


def test_audit_chain_detects_tampering(env):
    _, s, a, _ = env
    for i in range(3):
        a.record("u1", "approve", f"doc:{i}", {"n": i}, role="lead")
    assert a.verify()["ok"]
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        s.x("UPDATE audit SET detail='{}' WHERE seq=2")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        s.x("DELETE FROM audit WHERE seq=3")
    s.x("DROP TRIGGER audit_no_update")  # someone with the file can; the chain still tells
    s.x("UPDATE audit SET detail='{\"n\": 9}' WHERE seq=2")
    assert a.verify() == {"ok": False, "broken_at": 2}


def test_roles():
    r = Roles({"ann": {"name": "Ann", "role": "admin"}, "bo": {"name": "Bo", "role": "viewer"}}, {"settings.edit": ["admin"]})
    assert r.can("ann", "settings.edit") and not r.can("bo", "settings.edit")
    with pytest.raises(Forbidden):
        r.require("bo", "settings.edit")


def test_an_old_database_is_brought_up_to_date_once(tmp_path):
    path = str(tmp_path / "old.db")
    s = Store(path)
    s.put("ticket", "a", {"n": 1})
    s.x("DROP TRIGGER audit_no_update")
    s.x("DROP TABLE deliveries")
    s.x("UPDATE schema_version SET version=8")
    s = Store(path)
    assert s.get("ticket", "a")["n"] == 1 and s.first_time("x") and not s.first_time("x")
    assert s.x("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0] == 2
    s.x("UPDATE schema_version SET version=99")
    with pytest.raises(RuntimeError, match="newer"):
        Store(path)


def test_paging_and_search():
    s = Store()
    for i in range(7):
        s.put("ticket", f"t{i}", {"title": f"Tag {i} is 100% off"}, status="open" if i % 2 else "closed")
    a, b = s.page("ticket", limit=5), s.page("ticket", limit=5, offset=5)
    assert a["total"] == 7 and len({x["_id"] for x in a["items"] + b["items"]}) == 7
    assert s.page("ticket", "open")["total"] == 3 and s.page("ticket", q="TAG 3")["total"] == 1
    assert s.page("ticket", q="100%")["total"] == 7 and s.page("ticket", q="1%0")["total"] == 0 and s.page("ticket", q="t_g")["total"] == 0
