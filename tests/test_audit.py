import copy
import json

from conftest import ROOT
from trackaudit.audit import audit, load_plan
from trackaudit.report import load_capture

CAP = load_capture()
PLAN = load_plan()


def keys(rep):
    return {f"{f['rule']}:{f['step']}:{f['event']}" for f in rep["findings"]}


def test_finds_every_planted_bug_and_nothing_else():
    expected = set(json.loads((ROOT / "recordings/expected_findings.json").read_text())["expected"])
    assert keys(audit(CAP, PLAN)) == expected


def test_ranked_by_severity():
    sev = [f["severity"] for f in audit(CAP, PLAN)["findings"]]
    order = ["critical", "high", "medium", "low"]
    assert sev == sorted(sev, key=order.index)
    assert [f["id"] for f in audit(CAP, PLAN)["findings"]][:2] == ["F-01", "F-02"]


def fixed_capture():
    """The same funnel with every planted bug repaired."""
    cap = copy.deepcopy(CAP)
    steps = {s["step"]: s for s in cap["steps"]}
    home = steps["home"]
    home["hits"] = [h for h in home["hits"] if h["consent"] == "granted"]
    for p in home["dataLayer"]:
        for i, it in enumerate(p.get("items") or []):
            it.setdefault("item_id", f"SKU-{i}")
    for p in steps["product"]["dataLayer"]:
        if p.get("event") == "addToCart":
            p["event"] = "add_to_cart"
        if p.get("event") == "view_item":
            p["value"] = 49.9
    for p in steps["cart"]["dataLayer"]:
        if p.get("event") == "begin_checkout":
            p["currency"] = "EUR"
    chk = steps["checkout"]["dataLayer"]
    for p in chk:
        p.pop("user_email", None)
    for h in steps["checkout"]["hits"]:
        h["params"].pop("user_email", None)
    chk.append({"event": "add_payment_info", "currency": "EUR", "value": 49.9,
                "items": [{"item_id": "SKU-APR-01", "item_name": "Linen apron", "price": 49.9, "quantity": 1}]})
    twice = [h for h in steps["purchase"]["hits"] if h["en"] == "purchase"][1:]
    steps["purchase"]["hits"] = [h for h in steps["purchase"]["hits"] if h not in twice]
    pur = steps["purchase"]["dataLayer"]
    first = next(i for i, p in enumerate(pur) if p.get("event") == "purchase")
    steps["purchase"]["dataLayer"] = [p for i, p in enumerate(pur) if p.get("event") != "purchase" or i == first]
    return cap


def test_clean_funnel_has_no_findings_and_full_health():
    rep = audit(fixed_capture(), PLAN)
    assert rep["findings"] == [] and rep["health"] == 100


def test_each_rule_on_its_own():
    cap = fixed_capture()
    cap["steps"][1]["dataLayer"].append({"event": "view_item", "currency": "eur", "value": 1, "items": []})
    rules = {f["rule"] for f in audit(cap, PLAN)["findings"]}
    assert "wrong_type" in rules            # lowercase currency and empty items


def test_pii_by_value_not_only_by_name():
    cap = fixed_capture()
    cap["steps"][3]["dataLayer"].append({"event": "add_shipping_info", "currency": "EUR", "value": 1, "shipping_tier": "x@y.example",
                                         "items": [{"item_id": "a", "item_name": "b", "price": 1, "quantity": 1}]})
    f = [f for f in audit(cap, PLAN)["findings"] if f["rule"] == "pii"]
    assert f and "***" in f[0]["evidence"]["value"]           # the email is masked in the report


def test_consent_leak_needs_a_denied_hit():
    cap = fixed_capture()
    cap["steps"][2]["hits"].append({"en": "view_cart", "params": {}, "consent": "denied", "page": "cart.html"})
    assert any(f["rule"] == "consent_leak" and f["step"] == "cart" for f in audit(cap, PLAN)["findings"])
