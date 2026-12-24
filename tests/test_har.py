"""Recordings from other sites: what is read from a HAR file, what is reported, and that the page and
the service agree on it."""
import copy
import json
import random
import runpy
from urllib.parse import urlencode

import pytest
from test_engine import PLAN, node, plain
from test_service import auth, client, fresh

from conftest import ROOT
from trackaudit.har import NotHar, audit_har, check, read

SAMPLE = json.loads((ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8"))


def ga4(at, page="/", tid="G-1", gcs="G111", host="region1.google-analytics.com", body=None, error=None, **f):
    url = f"https://{host}/g/collect?" + urlencode({"v": 2, "tid": tid, **({"gcs": gcs} if gcs else {}), "dl": "https://shop.test" + page, "dt": "T", **f})
    return entry(at, url, body, error)


def meta(at, page="/", ev="Purchase", **f):
    return entry(at, "https://www.facebook.com/tr/?" + urlencode({"id": 1, "ev": ev, "dl": "https://shop.test" + page, **f}))


def entry(at, url, body=None, error=None):
    e = {"startedDateTime": f"2026-12-10T10:00:{at:06.3f}Z", "request": {"method": "GET", "url": url}, "response": {"status": 204}}
    if body is not None:
        e["request"]["postData"] = {"text": body}
    if error:
        e["response"] = {"status": 0, "_error": error}
    return e


def har(*entries):
    return {"log": {"entries": list(entries)}}


def rules(*entries, plan=None):
    return [(f["rule"], f["event"]) for f in check(read(har(*entries)), plan)["findings"]]


BUY = {"en": "purchase", "ep.transaction_id": "A-1", "cu": "EUR", "epn.value": "10", "pr1": "id1~nmApron~pr10~qt1"}


def test_the_sample_shows_its_planted_problems():
    r = audit_har(SAMPLE)
    assert r["site"] == "fernhill.example" and [s["step"] for s in r["steps"]] == ["/", "/products/linen-apron", "/cart", "/checkout", "/thank-you"]
    assert sorted((f["rule"], f["step"]) for f in r["findings"]) == sorted([
        ("meta_consent", "/"), ("meta_consent", "/products/linen-apron"), ("meta_consent", "/products/linen-apron"), ("meta_consent", "/thank-you"), ("pii", "/checkout"),
        ("repeat_hit", "/"), ("missing_param", "/cart"), ("meta_event_id", "/thank-you"), ("value_mismatch", "/thank-you"), ("wrong_type", "/products/linen-apron")])
    assert "jane" not in json.dumps(r)


def test_the_sample_file_is_the_one_the_script_writes():
    assert runpy.run_path(str(ROOT / "scripts" / "make_sample_har.py"))["ENTRIES"] == SAMPLE["log"]["entries"]


def test_a_clean_visit_has_no_findings():
    assert rules(ga4(1, en="page_view"), ga4(2, "/ty", **BUY), meta(2.1, "/ty", eid="o1", **{"cd[value]": "10.00", "cd[currency]": "EUR"})) == []


def test_two_properties_are_not_a_duplicate_but_two_hits_to_one_are():
    assert rules(ga4(1, **BUY), ga4(1.1, tid="G-2", **BUY)) == []
    assert rules(ga4(1, **BUY), ga4(5, "/again", **BUY)) == [("duplicate_event", "purchase")]
    assert rules(ga4(1, en="page_view"), ga4(1.2, en="page_view")) == [("repeat_hit", "page_view")]
    assert rules(ga4(1, en="page_view"), ga4(9, en="page_view")) == []                          # a reload


def test_meta_is_blamed_only_when_ads_stay_denied():
    denied, granted = {"gcs": "G100", "en": "page_view"}, {"gcs": "G111", "en": "scroll"}
    assert ("meta_consent", "PageView") in rules(ga4(1, **denied), meta(2, ev="PageView"), ga4(3, gcs="G100", en="scroll"))
    assert rules(ga4(1, **denied), meta(2, ev="PageView"), ga4(3, **granted)) == []             # accepted in between
    assert rules(ga4(1, **denied), meta(2, ev="PageView")) == []                                # nothing says so afterwards


def test_missing_consent_state_and_blocked_requests_are_named():
    assert rules(ga4(1, gcs=None, en="page_view")) == [("consent_signal", "page_view")]
    cap = read(har(ga4(1, en="page_view"), ga4(2, error="net::ERR_BLOCKED_BY_CLIENT", **BUY)))
    assert [h["en"] for h in cap["steps"][0]["hits"]] == ["page_view"] and [f["rule"] for f in check(cap)["findings"]] == ["blocked"]


def test_batches_first_party_hosts_and_missing_times():
    e = ga4(3, "/b", host="metrics.shop.test", body="en=view_cart&cu=EUR&epn.value=1\r\nen=scroll&dl=https%3A%2F%2Fshop.test%2Fc")
    del e["startedDateTime"]
    cap = read(har(ga4(1, en="page_view"), e))
    assert [(s["step"], [h["en"] for h in s["hits"]]) for s in cap["steps"]] == [("/", ["page_view"]), ("/b", ["view_cart"]), ("/c", ["scroll"])]


def test_your_own_plan_can_name_pages():
    plan = copy.deepcopy(PLAN)
    plan["events"]["purchase"]["steps"] = ["/thank-you"]
    assert ("missing_event", "purchase") in rules(ga4(1, "/thank-you", en="page_view"), plan=plan)


@pytest.mark.parametrize("junk", [None, [], {}, {"log": None}, {"log": {"entries": 3}}, {"log": {"entries": [None, 1, {}, {"request": {"url": 5}}]}}, har(entry(1, "https://shop.test/"))])
def test_files_without_tracking_are_refused(junk):
    with pytest.raises(NotHar) as e:
        read(junk)
    assert node([{"kind": "har", "har": junk}]) == [{"bad": str(e.value)}]


def damaged(rnd):
    h = copy.deepcopy(SAMPLE)
    entries = h["log"]["entries"]
    bits = ["&en=purchase", "&ep.note=%", "&ep.name=%C4%8Cedo+%2B387", "&ep.phone=%2B387%2061%20123%20456", "&pr1=id1~nma~~b~k0x~v0~pr1e999~qtx", "&pr2=", "&gcs=G1", "&gcs=G100", "&gcs=G110", "&epn.value=-0.005", "&epn.value=1e3",
            "&dl=https%3A%2F%2Fu%3Ap%40Shop.TEST%3A8443%2F%25C5%25BEuto%2F%25ff%3Fphone%3D1", "&dl=nonsense", "&uid=a%40b.test", "&up.plan=gold", "&cd[value]=9.995", "&ud[em]=x%40y.test", "&ud[em]=" + "a" * 64, "&ev=Purchase", "&eid=", "&tid=G-OTHER", "&dt="]
    for _ in range(rnd.randint(1, 8)):
        e = rnd.choice(entries)
        act = rnd.randrange(6)
        if act < 3:
            e["request"]["url"] += rnd.choice(bits)
        elif act == 3:
            entries.append(copy.deepcopy(e))
        elif act == 4:
            e["startedDateTime"] = rnd.choice([None, "2026-02-30T10:00:00Z", "2026-12-10T12:00:30.5+02:00", "2026-12-10T10:00:59.1234567Z", "yesterday", 5])
        else:
            e["request"]["postData"] = rnd.choice([{"text": "en=purchase&ep.transaction_id=FH-20977\nen=scroll"}, {"params": [{"name": "ev", "value": "Lead"}, {"name": 1}]}, None, {"text": 4},
                                                   {"text": '--b\r\nContent-Disposition: form-data; name="ev"\r\n\r\nPurchase\r\n--b\r\nContent-Disposition: form-data; name="cd[value]"\r\n\r\n12.5\r\n--b--'}])
    return h


def test_the_page_and_the_service_agree():
    rnd = random.Random(5)
    files = [SAMPLE] + [damaged(rnd) for _ in range(200)]
    for h, js in zip(files, node([{"kind": "har", "har": h} for h in files])):
        cap = read(h)
        assert plain(cap) == js["cap"]
        assert plain(check(cap)) == js["rep"]


def test_command_line(tmp_path, capsys):
    from trackaudit.__main__ import main
    assert main(["har", str(ROOT / "samples" / "fernhill.har"), "--out", str(tmp_path)]) == 1
    assert "Meta Purchase sent while ad consent was denied" in capsys.readouterr().out and json.loads((tmp_path / "har-report.json").read_text())["health"] < 50
    (tmp_path / "bad.har").write_text("not json")
    for name in ("bad.har", "missing.har"):
        with pytest.raises(SystemExit) as e:
            main(["har", str(tmp_path / name)])
        assert e.value.code == 2


def test_api():
    svc = fresh({})[0]
    c = client(svc)
    assert c.post("/api/har", json=SAMPLE).status_code == 401 and c.post("/api/har", json=SAMPLE, headers=auth("hana")).status_code == 403
    r = c.post("/api/har", json=SAMPLE, headers=auth("kofi"))
    assert r.status_code == 200 and r.json()["counts"]["critical"] == 5 and "jane" not in r.text
    assert svc.audit.entries()[0]["action"] == "recording.audited"
    assert c.post("/api/har", json={"log": {}}, headers=auth("kofi")).status_code == 409
