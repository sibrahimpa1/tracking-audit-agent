"""Edge cases that once gave a wrong result, lost work or crashed. One test per problem."""
import copy
import json

import pytest
from test_engine import BASE, PLAN, SERVER, SESSIONS, node, plain
from test_ledger import order
from test_service import auth, client, drain, fresh

from trackaudit import capi, containers, gtm, ledger
from trackaudit.audit import audit
from trackaudit.explain import check
from trackaudit.preview import preview

PII = "pii:checkout:add_shipping_info"


def step(pushes, hits=(), name="purchase"):
    return {"steps": [{"step": name, "page": "p", "dataLayer": pushes, "hits": list(hits)}]}


def purchase(tx):
    return {"event": "purchase", "transaction_id": tx, "currency": "EUR", "value": 1, "items": [{"item_id": "a", "item_name": "b", "price": 1, "quantity": 1}]}


# ------------------------------------------------------------------ money
def test_a_refund_takes_out_what_the_duplicate_added():
    """The discount is missing in GA4: the order is 45.00, the copy was counted at 50.00."""
    orders = [order("A-1", 4500)]
    r = ledger.reconcile(orders, [{"id": "A-1", "value": 5000}, {"id": "A-1-old", "value": 5000}])
    assert r["causes"]["duplicate"]["cents"] == 5000
    assert [e["events"][0]["params"]["value"] for e in ledger.refund_events(orders, r)] == [50.0]


# ------------------------------------------------------------------ the rules
@pytest.mark.parametrize("tx", [["A-1"], {"id": "A-1"}])
def test_an_odd_transaction_id_does_not_stop_the_audit(tx):
    cap = step([purchase(tx), purchase(tx)])
    py = audit(cap, PLAN)
    assert "duplicate_event" in {f["rule"] for f in py["findings"]}
    assert plain({k: py[k] for k in ("findings", "counts", "health")}) == node([{"kind": "audit", "capture": cap}])[0]


def test_titles_and_fixes_hide_personal_data_too():
    """Titles go to Slack, Jira and the model."""
    cap = step([purchase("jane@example.com"), purchase("jane@example.com"), {"event": "Signup jane@example.com"}])
    py = audit(cap, PLAN)
    assert "jane@example.com" not in json.dumps(py)
    assert plain({k: py[k] for k in ("findings", "counts", "health")}) == node([{"kind": "audit", "capture": cap}])[0]


def test_a_pixel_event_is_paired_by_id_before_by_name():
    """Two purchases, one server event: the one with the same ID is the match, whatever the order."""
    cap = step([])
    cap["steps"][0]["pixel"] = [{"event_name": "Purchase", "event_id": None, "params": {}}, {"event_name": "Purchase", "event_id": "order_9", "params": {}}]
    server = [{"event_name": "Purchase", "event_id": "order_9"}]
    py = capi.check(cap, server)
    assert [r["status"] for r in py["rows"]] == ["browser only", "deduplicated"] and py["findings"] == []
    assert plain(py) == node([{"kind": "capi", "capture": cap, "server": server}])[0]


def test_an_explanation_with_part_of_a_number_is_rejected():
    f = {"rule": "duplicate_event", "event": "purchase", "detail": "2 hits for FH-10482"}
    assert check("purchase is sent 2 times for order 10482.", f, set()) == []
    assert check("purchase is sent 2 times, 104 orders are wrong.", f, set())


# ------------------------------------------------------------------ containers
def exceptions():
    """A trigger used only as an exception, and a variable used only by a trigger or another variable."""
    c = copy.deepcopy(BASE[43])
    cv = c["containerVersion"]
    cv["trigger"].append({"triggerId": "90", "name": "Staff", "type": "CUSTOM_EVENT", "customEventFilter": [
        {"type": "EQUALS", "parameter": [{"key": "arg0", "value": "{{_event}}"}, {"key": "arg1", "value": "purchase"}]}],
        "filter": [{"type": "EQUALS", "parameter": [{"key": "arg0", "value": "{{Is staff}}"}, {"key": "arg1", "value": "true"}]}]})
    cv["variable"] += [{"variableId": "90", "name": "Is staff", "type": "jsm", "parameter": [{"key": "javascript", "value": "{{Staff cookie}}"}]},
                       {"variableId": "91", "name": "Staff cookie", "type": "k", "parameter": []},
                       {"variableId": "93", "name": 'Größe "XL"', "type": "k", "parameter": []},
                       {"variableId": "92", "name": "Left over", "type": "k", "parameter": []}]
    tag = next(t for t in cv["tag"] if t["tagId"] == "7")
    tag["blockingTriggerId"], tag["notes"] = ["90"], '{{Größe "XL"}}'
    return c


def test_removing_what_is_unused_keeps_exceptions_and_what_they_read():
    c = exceptions()
    cv = containers.apply(c, [{"do": "tidy"}])["containerVersion"]
    assert "Staff" in {t["name"] for t in cv["trigger"]}
    names = {v["name"] for v in cv["variable"]}
    assert {"Is staff", "Staff cookie", 'Größe "XL"'} <= names and "Left over" not in names
    unused = [f["title"] for f in gtm.check(c, SESSIONS["shop-fixed"]["EEA/accept"], PLAN)["findings"] if f["rule"] == "gtm_unused"]
    assert unused == ["variable 'Left over' is not used by any tag"]
    js = node([{"kind": "open", "container": c, "edits": [{"do": "tidy"}], "shop": "shop-fixed"}])[0]
    assert js["draft"]["containerVersion"] == cv and [f["title"] for f in js["lint"] if f["rule"] == "gtm_unused"] == unused


def test_a_new_tag_the_replay_can_not_run_is_not_called_safe():
    c = copy.deepcopy(BASE[43])
    c["containerVersion"]["tag"].append({"tagId": "70", "name": "Ads", "type": "awct", "firingTriggerId": ["15"]})
    r = preview(BASE[43], c, SESSIONS["shop-fixed"], PLAN, SERVER)
    assert not r["safe"] and r["unchecked"] == ["tag Ads (awct)"]
    same = preview(c, c, SESSIONS["shop-fixed"], PLAN, SERVER)
    assert same["safe"] and same["unchecked"] == [] and same["not_simulated"] == ["tag Ads (awct)"]     # live already


def test_a_session_from_another_visitor_can_be_replayed():
    r = preview(BASE[43], BASE[42], {"US/accept": SESSIONS["shop-fixed"]["US/accept"]}, PLAN)
    assert not r["safe"]


# ------------------------------------------------------------------ tickets
def test_a_ticket_jira_never_got_is_filed_by_the_next_audit():
    svc, clock = fresh({"a": "buggy", "b": "buggy"})
    svc.adapters["Jira"].fail_next(1000)
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.adapters["Jira"]._fail.clear()
    key = svc.s.get("ticket", PII)["key"]
    svc.run_audit(None, "b")
    drain(svc, clock)
    t = svc.s.get("ticket", PII)
    assert t["_status"] == "open" and t["key"] == key


def test_retrying_an_old_close_does_not_close_a_problem_that_came_back():
    svc, clock = fresh({"a": "buggy", "b": "fixed", "c": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    svc.adapters["Jira"].fail_next(1000)
    svc.run_audit(None, "b")
    drain(svc, clock)
    svc.adapters["Jira"]._fail.clear()
    svc.run_audit(None, "c")
    drain(svc, clock)
    dead = next(j for j in svc.jobs.list("dead") if j["payload"].get("fp") == PII)
    svc.error_action("ravi", dead["id"], "retry")
    drain(svc, clock)
    assert svc.s.get("ticket", PII)["_status"] == "open"


def test_accepting_a_risk_survives_a_jira_outage():
    svc, clock = fresh({"a": "buggy"})
    svc.run_audit(None, "a")
    drain(svc, clock)
    jira = svc.adapters["Jira"]
    jira.fail_next(1)
    r = client(svc).post(f"/api/tickets/{PII}/accept", json={"reason": "known", "until": "2027-01-01"}, headers=auth("ines"))
    assert r.status_code == 200
    drain(svc, clock)
    assert [c["text"] for c in jira.calls if c["op"] == "comment"][-1] == "known" and not jira._fail


# ------------------------------------------------------------------ the API
def test_a_ticket_for_an_event_with_a_slash_can_be_accepted():
    svc, clock = fresh({"a": "buggy"})
    svc.s.put("ticket", "event_name_format:home:add/to/cart", {"key": "FERN-900", "history": []}, status="open")
    r = client(svc).post("/api/tickets/event_name_format:home:add%2Fto%2Fcart/accept", json={"reason": "x", "until": "2027-01-01"}, headers=auth("ines"))
    assert r.status_code == 200 and r.json()["_status"] == "accepted"


def test_a_job_number_out_of_range_is_not_a_crash():
    c = client(fresh({})[0])
    assert c.post(f"/api/errors/{10 ** 20}/retry", headers=auth("ravi")).status_code == 422


# ------------------------------------------------------------------ requests from real sites
def test_requests_are_read_the_way_sites_send_them():
    from trackaudit.sitewalk import _is_meta, parse_ga4, parse_meta
    assert not _is_meta("https://notfacebook.com/tr?ev=Purchase") and _is_meta("https://www.facebook.com/tr/?ev=Purchase")
    json.loads(json.dumps(parse_ga4("https://x.test/g/collect?en=purchase&epn.value=nan&epn.tax=inf")), parse_constant=pytest.fail)
    assert parse_meta("https://www.facebook.com/tr/", "id=1&ev=Purchase&eid=o1&cd[value]=5")["event_id"] == "o1"      # long events go out as POST
    h = parse_ga4("https://x.test/g/collect?en=purchase&cu=EUR&epn.value=5&pr1=idA1~nmApron~pr49.9~qt2~k0size~v0L&pr2=nmMug~qt1")[0]["params"]
    assert h == {"value": 5, "currency": "EUR", "items": [{"item_id": "A1", "item_name": "Apron", "price": 49.9, "quantity": 2, "size": "L"}, {"item_name": "Mug", "quantity": 1}]}


# ------------------------------------------------------------------ the page
def test_the_page_keeps_your_place(tmp_path):
    """A reload keeps the chosen days and the search, and the skip link leaves the view alone."""
    from test_app import go, opened

    from trackaudit.site import build, payload
    with opened(build(tmp_path / "i.html", payload())) as page:
        go(page, "revenue", ".bridge")
        page.click("[data-act=day][data-v='2']")
        page.fill("[data-on=oq]", "FH-1")
        was = page.inner_text(".block")
        page.reload()
        assert page.get_attribute("[data-act=day][data-v='1']", "aria-pressed") == "false" and page.inner_text(".block") == was
        page.eval_on_selector("a[href='#app']", "e => e.click()")
        assert page.evaluate("location.hash").startswith("#revenue") and page.evaluate("document.activeElement.id") == "app"
