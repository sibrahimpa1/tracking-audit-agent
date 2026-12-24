"""One regression test per security or reliability problem that was found and fixed."""
import copy
import json
import sqlite3
import threading

import pytest
from test_service import auth, client, drain, fresh

from trackaudit import service as S
from trackaudit.audit import audit, load_plan
from trackaudit.platform.adapters import Mock, Off
from trackaudit.platform.jobs import Jobs, Permanent
from trackaudit.platform.store import Conflict, Store
from trackaudit.report import build, load_capture

ITEM = "item_incomplete:home:view_item_list"


# ------------------------------------------------------------------ who may call the API
@pytest.mark.parametrize("path", ["/api/runs", "/api/tickets", "/api/recon", "/api/jobs", "/api/errors", "/api/audit", "/api/logs", "/api/health"])
def test_reads_need_a_token(path):
    c = client(fresh({})[0])
    assert c.get(path).status_code == 401
    assert c.get(path, headers={"X-User": "ravi"}).status_code == 401          # a name is not a credential
    assert c.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get(path, headers=auth("hana")).status_code == 200


def test_dev_auth_is_opt_in():
    c = client(fresh({})[0], dev_auth=True)
    assert c.get("/api/runs", headers={"X-User": "ines"}).status_code == 200
    assert c.get("/api/runs", headers={"X-User": "nobody"}).status_code == 403


def test_the_service_does_not_start_open(monkeypatch):
    pytest.importorskip("fastapi")
    from trackaudit import api
    monkeypatch.delenv("TALLY_TOKENS", raising=False)
    monkeypatch.delenv("TALLY_DEV_AUTH", raising=False)
    with pytest.raises(RuntimeError, match="TALLY_TOKENS"):
        api._app()
    with pytest.raises(RuntimeError, match="sha256"):
        api.parse_tokens("ines:plain-text-token")


def test_only_admins_run_the_worker():
    c = client(fresh({})[0])
    assert c.post("/api/worker/run", headers=auth("hana")).status_code == 403
    assert c.post("/api/worker/run", headers=auth("ravi")).status_code == 200


# ------------------------------------------------------------------ what the API accepts
@pytest.mark.parametrize("base", ["file:///etc/", "http://169.254.169.254/latest/", "http://localhost:9200/", "https://shop.example.evil.test/",
                                  "https://shop.example@evil.test/", "https://shop.example/../"])
def test_the_browser_only_opens_listed_shops(base):
    svc, _ = fresh({})
    svc.allowed_bases = ["https://shop.example/"]
    c = client(svc)
    assert c.post("/api/audits/run", json={"night": "a", "base": base}, headers=auth("kofi")).status_code == 409
    assert svc.jobs.list() == []
    assert c.post("/api/audits/run", json={"night": "a", "base": "https://shop.example"}, headers=auth("kofi")).status_code == 202


def test_bad_input_is_refused_not_a_crash():
    c = client(fresh({})[0])
    assert c.post("/api/audits/run", json={}, headers=auth("ines")).status_code == 422
    assert c.post("/api/audits/run", json={"night": "<script>"}, headers=auth("ines")).status_code == 422
    assert c.post("/api/recon/run", json={"day": ["x"]}, headers=auth("ines")).status_code == 422
    assert c.post("/api/errors/999/retry", headers=auth("ravi")).status_code == 404


def test_large_bodies_are_cut_off():
    c = client(fresh({})[0])
    assert c.post("/api/audits/run", content=b"x" * 70_000, headers=auth("ines")).status_code == 413
    assert c.post("/api/audits/run", content=(b"x" * 1000 for _ in range(100)), headers=auth("ines")).status_code == 413


@pytest.mark.parametrize("key,value", [("recon_tolerance", "abc"), ("recon_tolerance", 0), ("audit_hour", 24), ("audit_hour", True),
                                       ("alert_channel", "<!channel>"), ("ticket_project", "x'; drop")])
def test_settings_are_checked(key, value):
    svc, _ = fresh({})
    with pytest.raises(ValueError):
        svc.update_setting("ravi", key, value)
    assert svc.s.setting(key) == S.DEFAULT_SETTINGS[key]


def test_errors_do_not_leak_and_headers_are_set():
    svc, _ = fresh({})
    svc.s.list = lambda *a, **k: 1 / 0
    r = client(svc).get("/api/runs", headers=auth("ines"))
    assert r.status_code == 500 and r.json() == {"detail": "Something went wrong."}
    ok = client(fresh({})[0]).get("/healthz")
    assert ok.headers["X-Content-Type-Options"] == "nosniff" and "default-src 'none'" in ok.headers["Content-Security-Policy"]


# ------------------------------------------------------------------ personal data
def test_personal_data_never_reaches_the_report():
    cap = load_capture()
    ship = next(p for p in cap["steps"][3]["dataLayer"] if p.get("event") == "add_shipping_info")
    ship.update(phone=38761123456, note="call +387 61 123 456", page_location="https://shop.example/?e=jane.doe%40example.com")
    del ship["currency"]                                                     # a second finding with the same push as evidence
    text = json.dumps(build(cap))
    for secret in ("jane.doe", "38761123456", "123 456"):
        assert secret not in text
    params = {f["evidence"]["param"] for f in audit(cap)["findings"] if f["rule"] == "pii"}
    assert params == {"user_email", "phone", "note", "page_location"}


def test_order_ids_and_times_are_not_phone_numbers():
    cap = load_capture()
    for p in cap["steps"][4]["dataLayer"]:
        if p.get("event") == "purchase":
            p.update(transaction_id="1795100120", coupon="2026-12-24")
    assert not [f for f in audit(cap)["findings"] if f["rule"] == "pii" and f["step"] == "purchase"]


def test_personal_data_added_by_a_tag_is_found():
    cap = load_capture()
    cap["steps"][2]["hits"][0]["params"]["user_email"] = "a.b@example.com"
    assert [f for f in audit(cap)["findings"] if f["rule"] == "pii" and f["step"] == "cart"]


def test_slack_text_can_not_ping_the_channel():
    svc, clock = fresh({})
    svc.notify("'<!channel>' <https://evil.test|click>", "n")
    drain(svc, clock, 1)
    assert "<" not in svc.adapters["Slack"].calls[0]["text"]


def test_page_data_can_not_break_out_of_the_script(tmp_path):
    from trackaudit.site import build as site, payload
    data = payload()
    data["sessions"]["shop"]["EEA/accept"]["steps"][0]["dataLayer"].append({"event": "</script><!--<script><img src=x onerror=alert(1)>"})
    html = site(tmp_path / "index.html", data).read_text()
    assert "<img src=x" not in html and html.count("</script>") == html.count("<script")


# ------------------------------------------------------------------ jobs that survive crashes
def store_at(t):
    clock = [t]
    return Store(clock=lambda: clock[0]), clock


def test_a_job_is_taken_over_when_its_worker_dies():
    s, clock = store_at(1000.0)
    j, done = Jobs(s, lease=60), []
    j.handler("k")(lambda p, job: done.append(job["attempts"]))
    j.enqueue("k", {})
    assert j.claim()["attempts"] == 1                                        # and the process is killed here
    assert j.run_due() == []
    clock[0] += 61
    assert [x["status"] for x in j.run_due()] == ["done"] and done == [2]


def test_a_late_worker_does_not_overwrite_the_result():
    s, clock = store_at(1000.0)
    j = Jobs(s, lease=60)
    j.handler("k")(lambda p, job: job["attempts"])
    j.enqueue("k", {})
    slow = j.claim()
    clock[0] += 61
    j.run_due()
    assert j._run(slow)["status"] == "superseded" and j.get(slow["id"])["result"] == 2


def test_a_job_that_always_kills_its_worker_ends_in_the_error_queue():
    s, clock = store_at(1000.0)
    j = Jobs(s, lease=60)
    j.handler("k")(lambda p, job: None)
    j.enqueue("k", {}, max_attempts=2)
    for _ in range(2):
        j.claim()
        clock[0] += 61
    assert j.run_due()[0]["status"] == "dead"


def test_two_processes_never_run_the_same_job(tmp_path):
    path, ran, lock = str(tmp_path / "q.db"), [], threading.Lock()
    first = Jobs(Store(path))
    for i in range(40):
        first.enqueue("k", {"i": i})

    def work():
        j = Jobs(Store(path))                                                # its own connection, like a second process

        @j.handler("k")
        def k(p, job):
            with lock:
                ran.append(p["i"])
        j.run_due()
    threads = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(ran) == list(range(40))


def test_a_dropped_job_can_be_asked_for_again():
    s, _ = store_at(1000.0)
    j = Jobs(s)
    j.handler("k")(lambda p, job: (_ for _ in ()).throw(Permanent("no")))
    first = j.enqueue("k", {}, key="audit:x")
    j.run_due()
    j.drop(first["id"])
    assert not j.enqueue("k", {}, key="audit:x")["duplicate"] and j.get(first["id"])["status"] == "queued"


def test_an_old_database_is_migrated(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL, idempotency_key TEXT UNIQUE,"
               " status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 4, run_after REAL NOT NULL,"
               " last_error TEXT, result TEXT, created_at REAL NOT NULL, finished_at REAL)")
    db.execute("INSERT INTO jobs (kind, payload, status, run_after, created_at) VALUES ('k', '{}', 'running', 0, 0)")
    db.commit()
    db.close()
    j = Jobs(Store(path))
    j.handler("k")(lambda p, job: None)
    assert j.run_due()[0]["status"] == "done"                                # stuck since the old version, picked up now


# ------------------------------------------------------------------ audits and tickets
def test_a_crash_while_saving_an_audit_leaves_nothing_half_done():
    svc, clock = fresh({"a": "fixed", "b": "regressed"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.run_audit(None, "b")
    real, svc.notify = svc.notify, lambda *a: (_ for _ in ()).throw(RuntimeError("killed"))
    svc.jobs.run_due()
    assert svc.s.get("run", "b") is None
    svc.notify = real
    drain(svc, clock)
    assert svc.s.get("run", "b")["new"] == ["duplicate_event:purchase:purchase"]
    assert sum("regression" in c["text"] for c in svc.adapters["Slack"].calls) == 1


def test_an_acceptance_ends_on_its_date():
    svc, clock = fresh({"a": "buggy", "b": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.accept("ines", ITEM, "January", "2026-12-05")
    clock[0] = S.DAY0 + 5 * 86400 + 7200
    svc.run_audit(None, "b")
    drain(svc, clock)
    t = svc.s.get("ticket", ITEM)
    assert t["_status"] == "open" and "accepted" not in t
    assert any("Accepted until today" in c.get("text", "") for c in svc.adapters["Slack"].calls)


@pytest.mark.parametrize("until", [None, "soon", "2026-11-30", "2020-01-01", "2099-01-01"])
def test_an_acceptance_needs_a_real_date(until):
    svc, clock = fresh({"a": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    with pytest.raises(ValueError):
        svc.accept("ines", ITEM, "x", until)


def test_a_retry_after_jira_answered_reuses_the_ticket_number():
    svc, clock = fresh({"a": "regressed"})
    svc.run_audit(None, "a")
    jira, seen = svc.adapters["Jira"], []

    def create(key, summary):
        seen.append(key)
        if len(seen) == 1:
            raise TimeoutError("read timed out")                             # Jira did create it
        return {"ok": True}
    jira.responses["create"] = create
    drain(svc, clock)
    assert seen[0] in seen[1:] and len({t["key"] for t in svc.s.list("ticket")}) == len(svc.s.list("ticket"))


def test_a_ticket_whose_close_failed_is_closed_by_the_next_audit():
    svc, clock = fresh({"a": "buggy", "b": "fixed", "c": "fixed"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.adapters["Jira"].fail_next(100)
    svc.run_audit(None, "b")
    drain(svc, clock)
    svc.adapters["Jira"]._fail.clear()
    assert svc.s.get("ticket", "pii:checkout:add_shipping_info")["_status"] == "open"
    svc.run_audit(None, "c")
    drain(svc, clock)
    assert svc.s.get("ticket", "pii:checkout:add_shipping_info")["_status"] == "closed"


def test_an_acceptance_does_not_overwrite_a_newer_ticket():
    svc, clock = fresh({"a": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    get = svc.s.get

    def stale(c, i):
        t = get(c, i)
        svc.s.put("ticket", ITEM, {k: v for k, v in t.items() if not k.startswith("_")}, status="closed")   # the worker, in between
        return t
    svc.s.get = stale
    with pytest.raises(Conflict):
        svc.accept("ines", ITEM, "x", "2027-01-01")


# ------------------------------------------------------------------ integrations that aren't there
def test_audits_run_without_gtm_jira_or_slack():
    svc, clock = fresh({"a": "fixed", "b": "regressed"})
    for k in ("GTM API", "Jira", "Slack"):
        svc.adapters[k] = Off(k)
    for n in "ab":
        svc.run_audit(None, n)
        drain(svc, clock)
    assert svc.s.get("run", "b")["cause"] is None and svc.jobs.list("dead") == []


def test_reconciliation_says_what_is_not_connected():
    svc, clock = fresh({})
    svc.adapters["Shop orders"] = Off("Shop orders")
    svc.run_recon("ravi", "2026-12-01")
    drain(svc, clock, 1)
    assert "not connected: Shop orders" in svc.jobs.list("dead")[0]["last_error"] and not svc.can_reconcile()


def test_a_day_without_orders_is_not_a_crash():
    svc, clock = fresh({})
    svc.adapters["Shop orders"] = Mock("o", {"orders": {"count": 0, "revenue": 0, "consent_rate": .8, "meta_match_rate": .8}})
    svc.adapters["GA4 Data API"] = Mock("g", {"purchases": {"count": 0, "revenue": 0}})
    svc.adapters["Meta Insights"] = Mock("m", {"purchases": {"count": 3}})
    svc.run_recon("ravi", "d")
    drain(svc, clock, 1)
    r = svc.s.get("recon", "d")
    assert r["gap_ga4"] == 0 and [f["source"] for f in r["flags"]] == ["Meta"]


def test_a_missing_browser_fails_the_job_not_the_worker(monkeypatch):
    from trackaudit import walker
    svc, clock = fresh({})
    svc.adapters["Browser"] = Mock("Browser", {"capture": lambda **kw: walker.find_chrome()})
    monkeypatch.setattr(walker.shutil, "which", lambda n: None)
    monkeypatch.setattr(walker.glob, "glob", lambda p: [])
    monkeypatch.setenv("CHROME", "")
    svc.run_audit(None, "a")
    assert svc.jobs.run_due()[0]["status"] == "retry"


def test_the_schedule_queues_each_day_once():
    from trackaudit.worker import tick
    svc, clock = fresh({})
    svc.adapters["Browser"] = Mock("Browser", {"capture": lambda **kw: copy.deepcopy(load_capture())})
    clock[0] = S.DAY0 + 3600
    tick(svc)
    assert svc.s.list("run") == []                                           # before audit_hour
    for _ in range(5):
        clock[0] += 3600
        tick(svc)
    assert [r["night"] for r in svc.s.list("run")] == ["2026-11-30"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "chrome://version", "javascript:alert(1)", "", "http://"])
def test_funnel_configs_only_open_web_pages(url):
    from trackaudit.sitewalk import check_config
    with pytest.raises(ValueError):
        check_config({"steps": [{"step": "home", "url": url}]})


def test_hostile_hits_are_parsed_without_a_crash():
    from trackaudit.sitewalk import parse_ga4
    assert parse_ga4("https://x.test/g/collect?en=purchase&epn.value=free")[0]["params"]["value"] == "free"
