import json
import random

import pytest
from test_service import auth, client

from trackaudit import ledger
from trackaudit import service as S

YES = {"analytics_storage": "granted", "ad_storage": "granted"}
NO = {"analytics_storage": "denied", "ad_storage": "denied"}


def order(i, value=5000, **kw):
    return dict({"id": i, "value": value, "region": "EEA", "consent": YES, "gpc": False, "refunded": False, "client_id": "1.1"}, **kw)


def effects(orders, rows, tool="ga4"):
    return {x["id"]: x["effects"] for x in ledger.reconcile(orders, rows, tool)["orders"]}


def test_every_difference_gets_its_cause():
    orders = [order("A-1"), order("A-2"), order("A-3", consent=NO), order("A-4", region="US", consent={}), order("A-5"), order("A-6", 4500), order("A-7", refunded=True), order("A-8", refunded=True)]
    rows = [{"id": "A-1", "value": 5000}, {"id": "A-2", "value": 5000}, {"id": "A-2-old", "value": 5000}, {"id": "A-6", "value": 5000}, {"id": "A-7", "value": 5000}, {"id": "TEST", "value": 100}]
    assert effects(orders, rows) == {"A-1": {}, "A-2": {"duplicate": 5000}, "A-3": {"consent": -5000}, "A-4": {"held": -5000}, "A-5": {"missing": -5000},
                                     "A-6": {"value": 500}, "A-7": {"refund": 5000}, "A-8": {}}
    r = ledger.reconcile(orders, rows)
    assert r["causes"]["unknown"] == {"cents": 100, "orders": 1, "label": "No matching order"} and r["reported"] == 25100


def test_an_order_id_is_matched_whole():
    ids = {"FH-1048": 1, "FH-10482": 1}
    assert ledger._order_of("order_FH-10482", ids) == "FH-10482" and ledger._order_of("FH-10482-lp", ids) == "FH-10482"
    assert ledger._order_of("FH-104820", ids) is None and ledger._order_of("", ids) is None


def test_the_bridge_adds_up_whatever_comes_in():
    rnd = random.Random(3)
    for _ in range(200):
        orders = [order(f"X-{i}", rnd.randint(0, 9999), region=rnd.choice(["EEA", "US-CA", "US", "??"]), consent=rnd.choice([YES, NO, {}]), gpc=rnd.random() < .3, refunded=rnd.random() < .3) for i in range(12)]
        rows = [{"id": rnd.choice(["", "order_"]) + f"X-{rnd.randrange(15)}" + rnd.choice(["", "-lp"]), "value": rnd.randint(-100, 9999)} for _ in range(rnd.randrange(25))]
        for tool in ("ga4", "meta"):
            r = ledger.reconcile(orders, rows, tool)
            assert r["net"] + sum(c["cents"] for c in r["causes"].values()) == r["reported"] == sum(x["value"] for x in rows)


@pytest.fixture(scope="module")
def run():
    return S.demo_run()


def test_the_demo_week_is_explained_to_the_cent(run):
    dup = {}
    for rec in run.s.list("recon"):
        for tool in ("ga4", "meta"):
            b = rec["ledger"][tool]
            assert b["net"] + sum(c["cents"] for c in b["causes"].values()) == b["reported"] and "unknown" not in b["causes"]
        dup[rec["day"]] = "duplicate" in rec["ledger"]["ga4"]["causes"]
    assert [d for d, x in dup.items() if x] == ["Mon 30 Nov", "Tue 1 Dec", "Thu 3 Dec", "Fri 4 Dec"]


def test_duplicates_start_and_stop_with_the_container_versions(run):
    for day in S.DAYS:
        b = run.s.get("ledger", day)
        for o, x in zip(b["orders"], b["ga4"]["orders"]):
            tags = {40: "-old", 42: "-lp"}
            assert all(e == o["id"] + tags[o["version"]] for e in x["extra"])


def test_refund_events_take_out_exactly_the_duplicates(run):
    b = run.s.get("ledger", "Fri 4 Dec")
    events = ledger.refund_events(b["orders"], b["ga4"])
    assert len(events) == b["ga4"]["causes"]["duplicate"]["orders"]
    real = {o["id"] for o in b["orders"]}
    assert all(e["events"][0]["params"]["transaction_id"] not in real and e["client_id"] for e in events)


def test_a_duplicate_under_the_real_id_is_never_refunded():
    o = [order("A-1")]
    assert ledger.refund_events(o, ledger.reconcile(o, [{"id": "A-1", "value": 5000}] * 2)) == []


def test_csv_in_and_out():
    orders = ledger.read_orders("\ufeffID,Value,Region,Analytics,Ads,Refunded\n=HYPERLINK(1),10.10,EEA,granted,denied,no\nB,5,US,,,yes\n")
    assert orders[0]["value"] == 1010 and orders[0]["consent"] == {"analytics_storage": "granted", "ad_storage": "denied"} and orders[1]["refunded"]
    out = ledger.orders_csv(orders, ledger.reconcile(orders, []))
    assert "'=HYPERLINK" in out and "\n=" not in out and ",-10.10,missing" in out
    for bad in ("a,b\n1,2\n", "id,value\n1,lots\n", "id,value\n1,NaN\n", ""):
        with pytest.raises(ValueError):
            ledger.read_orders(bad)
    with pytest.raises(ValueError, match="twice"):
        ledger.reconcile([order("A"), order("A")], [])


def test_cli(tmp_path, capsys):
    from trackaudit import containers, gtm
    from trackaudit.__main__ import main
    v = containers.versions(gtm.load())
    for n in (42, 43):
        (tmp_path / f"{n}.json").write_text(json.dumps(v[n]))
    assert main(["preview", str(tmp_path / "42.json")]) == 1 and "do not publish" in capsys.readouterr().out
    assert main(["preview", str(tmp_path / "43.json"), "--current", str(tmp_path / "42.json")]) == 0
    (tmp_path / "o.csv").write_text("id,value,client_id\nA-1,10,7.7\n")
    (tmp_path / "g.csv").write_text("id,value\nA-1,10\nA-1-old,10\n")
    assert main(["reconcile", "--orders", str(tmp_path / "o.csv"), "--ga4", str(tmp_path / "g.csv"), "--out", str(tmp_path / "out")]) == 0
    assert json.loads((tmp_path / "out" / "refunds.ndjson").read_text())["events"][0]["params"]["transaction_id"] == "A-1-old"


def test_api(run):
    from trackaudit import containers, gtm
    c = client(run)
    day = "/api/ledger/Fri 4 Dec"
    assert c.get(day, headers=auth("hana")).json()["ga4"]["causes"]["duplicate"]["orders"] > 50
    assert c.get(day + "/orders.csv", headers=auth("hana")).text.startswith("order,value")
    assert c.get(day + "/refunds", headers=auth("hana")).status_code == 403 and c.get(day + "/refunds", headers=auth("ravi")).status_code == 200
    assert c.get("/api/ledger/nope", headers=auth("ravi")).status_code == 404 and c.get(day).status_code == 401
    bad = containers.versions(gtm.load())[42]
    assert c.post("/api/preview", json={"container": bad}, headers=auth("hana")).status_code == 403
    r = c.post("/api/preview", json={"container": bad}, headers=auth("kofi"))
    assert r.status_code == 200 and not r.json()["safe"]
    for junk in ({}, {"containerVersion": []}, {"containerVersion": {"tag": [1]}}, {"containerVersion": {"tag": [{"name": "x"}], "trigger": "?"}}):
        assert c.post("/api/preview", json={"container": junk}, headers=auth("kofi")).status_code == 409, junk
    assert c.post("/api/preview", content=b" " * (5 * 1024 * 1024 + 1), headers=auth("kofi")).status_code == 413
