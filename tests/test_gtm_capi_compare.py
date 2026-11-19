import copy

from trackaudit import capi, gtm
from trackaudit.audit import audit, load_plan
from trackaudit.compare import compare
from trackaudit.report import build_demo, load_capture
from trackaudit.sitewalk import consent_from_gcs, parse_ga4, parse_meta

from conftest import ROOT

CAP, PLAN = load_capture(), load_plan()


def test_gtm_rules_and_root_causes():
    g = gtm.check(gtm.load(), CAP, PLAN)
    rules = {(f["rule"], f["severity"]) for f in g["findings"]}
    assert ("gtm_duplicate_tag", "critical") in rules and ("gtm_pii_param", "critical") in rules
    assert ("gtm_dead_trigger", "high") in rules and ("gtm_consent_setting", "high") in rules
    missing = [f["evidence"]["planned_event"] for f in g["findings"] if f["rule"] == "gtm_missing_tag"]
    assert missing == ["add_payment_info"]
    assert sum(f["rule"] == "gtm_unused" for f in g["findings"]) == 2


def test_dead_trigger_disappears_when_the_site_pushes_the_right_name():
    cap = copy.deepcopy(CAP)
    for s in cap["steps"]:
        for p in s["dataLayer"]:
            if p.get("event") == "addToCart":
                p["event"] = "add_to_cart"
    assert not [f for f in gtm.check(gtm.load(), cap, PLAN)["findings"] if f["rule"] == "gtm_dead_trigger"]


def test_capi_dedup():
    rows = {r["event"]: r["status"] for r in capi.check(CAP, capi.load_server())["rows"]}
    assert rows == {"ViewContent": "deduplicated", "AddToCart": "counted twice", "Purchase": "counted twice",
                    "InitiateCheckout": "server only"}
    fixed = load_capture(ROOT / "recordings" / "captures-fixed.json")
    assert not capi.check(fixed, capi.load_server())["findings"]


def test_before_after():
    c = compare(audit(CAP, PLAN), audit(load_capture(ROOT / "recordings" / "captures-fixed.json"), PLAN))
    assert {f["rule"] for f in c["open"]} == {"missing_param", "item_incomplete"}
    assert len(c["fixed"]) == 6 and not c["new"] and c["health_after"] > c["health_before"]


def test_demo_report_links_browser_findings_to_gtm():
    rep = build_demo()
    by = {f["rule"] + ":" + f["event"]: f for f in rep["findings"]}
    g = {f["id"]: f["rule"] for f in rep["gtm"]["findings"]}
    assert g[by["duplicate_event:purchase"]["root_causes"][0]] == "gtm_duplicate_tag"
    assert g[by["misnamed_event:addToCart"]["root_causes"][0]] == "gtm_dead_trigger"
    assert rep["compare"]["health_after"] == 89 and rep["health"] == 37


def test_ga4_and_meta_request_parsing():
    url = "https://region1.google-analytics.com/g/collect?v=2&tid=G-ABC123&gcs=G100&en=page_view"
    assert parse_ga4(url) == [{"en": "page_view", "params": {}, "consent": "denied", "tid": "G-ABC123"}]
    hits = parse_ga4("https://www.google-analytics.com/g/collect?v=2&tid=G-X&gcs=G111",
                     "en=add_to_cart&ep.currency=EUR&epn.value=49.9\nen=view_item&epn.value=10")
    assert [h["en"] for h in hits] == ["add_to_cart", "view_item"] and hits[0]["params"] == {"currency": "EUR", "value": 49.9}
    assert hits[0]["consent"] == "granted" and consent_from_gcs(None) == "unknown"
    m = parse_meta("https://www.facebook.com/tr/?id=1&ev=Purchase&eid=order_1&cd[value]=54.8&cd[currency]=EUR")
    assert m["event_id"] == "order_1" and m["params"] == {"value": "54.8", "currency": "EUR"}
    assert parse_meta("https://www.facebook.com/tr/?id=1&ev=PageView") is None
