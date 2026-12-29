"""The tracking plan: what is accepted, what a change to it does, and the draft made from a recording."""
import copy
import json

import pytest

from conftest import ROOT
from trackaudit import plans
from trackaudit.audit import audit, load_plan, on_step
from trackaudit.service import captures

PLAN = {k: v for k, v in load_plan().items() if k != "note"}


def changed(fn):
    p = copy.deepcopy(PLAN)
    fn(p)
    return p


def test_the_plan_in_use_is_clean():
    assert plans.clean(PLAN, PLAN) == PLAN and plans.diff(PLAN, plans.clean(PLAN, PLAN)) == []


@pytest.mark.parametrize("fn,words", [
    (lambda p: p.pop("events"), "needs its events"), (lambda p: p["events"].clear(), "1 to"),
    (lambda p: p["events"].update({"Bad Name": {"steps": ["home"]}}), "not a GA4 event name"),
    (lambda p: p["events"]["purchase"].update(steps=[]), "pages"), (lambda p: p["events"]["purchase"].update(steps="home"), "pages"),
    (lambda p: p["events"]["purchase"]["params"].update(value="money"), "can be"), (lambda p: p["events"]["purchase"]["params"].update({"<b>": "string"}), "parameter name"),
    (lambda p: p["events"]["purchase"].update(once_per="nope"), "not one of its parameters"), (lambda p: p.update(currency="euro"), "three-letter"),
    (lambda p: p.update(pii_param_names="email"), "list"), (lambda p: p["items_required"].update(x="items"), "can be")])
def test_a_broken_plan_is_refused(fn, words):
    with pytest.raises(ValueError, match=words):
        plans.clean(changed(fn), PLAN)


@pytest.mark.parametrize("junk", [None, [], "x", {"events": []}, {"events": {"a": None}}, {"events": {"a": {"steps": [1]}}}, {"events": {"a": {"steps": ["x"], "params": []}}}, {"events": {"a": {"steps": ["x"], "params": {"p": []}}}}, {"events": {"a": {"steps": ["x"], "once_per": []}}}])
def test_junk_is_refused_and_never_crashes(junk):
    with pytest.raises((ValueError, TypeError)) as e:
        plans.clean(junk, PLAN)
    assert e.type is ValueError


def test_patterns_cannot_be_replaced():
    assert plans.clean(changed(lambda p: p.update(pii_patterns={"x": "(a+)+$"})), PLAN)["pii_patterns"] == PLAN["pii_patterns"]


def test_diff_and_impact_name_what_changes():
    def fn(p):
        p["events"]["purchase"]["params"]["coupon"] = "string"
        p["events"]["begin_checkout"]["params"].pop("currency")
        p["events"]["sign_up"] = {"steps": ["purchase"], "params": {}}
        del p["events"]["view_cart"]
    new = plans.clean(changed(fn), PLAN)
    assert plans.diff(PLAN, new) == ["begin_checkout: currency removed", "purchase: coupon added", "sign_up added", "view_cart removed"]
    out = plans.impact(PLAN, new, captures()["fixed"])
    assert any("sign_up" in f["title"] for f in out["flags"]) and any("coupon" in f["title"] for f in out["flags"])
    assert any("begin_checkout" in f["title"] for f in out["clears"]) and out["after"] < out["before"]


def test_wildcard_pages():
    assert on_step("/orders/FH-1/thanks", ["/orders/*/thanks"]) and not on_step("/orders/thanks", ["/orders/*/thanks"]) and not on_step("/orders/a/b/thanks", ["/orders/*/thanks"])
    assert plans.page_pattern("/orders/FH-10482/thanks") == "/orders/*/thanks" and plans.page_pattern("/p/linen-apron") == "/p/linen-apron"


def test_a_draft_from_a_recording_fits_that_recording():
    from trackaudit.har import audit_har
    har = json.loads((ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8"))
    out = plans.from_recording(har, PLAN)
    draft = plans.clean(out["plan"], PLAN)
    assert draft == out["plan"] and "purchase" in draft["events"] and draft["events"]["purchase"]["once_per"] == "transaction_id"
    rules = {f["rule"] for f in audit_har(har, draft)["findings"]}
    assert not rules & {"missing_event", "missing_param", "param_type", "unplanned_param"}, rules


def test_personal_data_never_becomes_something_the_plan_asks_for():
    out = plans.learn([{"step": "/", "events": [{"event": "sign_up", "contact": "ann@example.com", "method": "form"}]}], PLAN)
    assert out["left_out"] == ["contact"] and out["plan"]["events"]["sign_up"]["params"] == {"method": "string"} and "contact" not in out["plan"]["allowed_extra_params"]


def test_a_draft_asks_only_for_what_every_hit_had():
    steps = [{"step": "/p/a", "events": [{"event": "view_item", "value": 1, "currency": "EUR", "note": "x"}, {"event": "scroll", "percent": 90}]},
             {"step": "/p/12345", "events": [{"event": "view_item", "value": 2.5, "currency": "EUR"}, {"event": "Bad Name"}]}]
    p = plans.learn(steps, PLAN)["plan"]
    assert p["events"] == {"view_item": {"steps": ["/p/a", "/p/*"], "params": {"value": "number", "currency": "currency"}}} and p["allowed_extra_params"] == ["note"] and p["currency"] == "EUR"


def test_the_audit_uses_the_plan_it_is_given():
    p = changed(lambda p: p["events"].pop("begin_checkout"))
    a, b = ({f["event"] for f in audit(captures()["fixed"], x)["findings"]} for x in (PLAN, p))
    assert "begin_checkout" in a and "begin_checkout" not in b


def test_the_page_drafts_and_compares_plans_the_same_way():
    from test_engine import node
    from trackaudit.har import read
    har = json.loads((ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8"))
    odd = [{"step": "/p/a1b2c3/x", "events": [{"event": "view_item", "value": 1, "currency": "EUR", "phone": "+387 61 123 456", "items": [{"item_id": "a", "price": 2}, {"item_id": "b"}, 7]},
                                              {"event": "view_item", "value": "x", "currency": "USD", "Zed": 1, "a b": 2, "none": None, "flag": True}, {"event": "scroll"}, {"event": 5}, {}]},
           {"step": "/", "events": [{"event": "purchase", "transaction_id": "FH-1", "items": [], "currency": "USD"}]}]
    visits = [[{"step": s["step"], "events": [{"event": h["en"], **h["params"]} for h in s["hits"]]} for s in read(har, PLAN)["steps"]], odd, []]
    drafts = [plans.learn(v, PLAN) for v in visits]
    other = changed(lambda p: (p["events"]["purchase"].pop("once_per"), p["events"]["purchase"]["params"].update(value="string", coupon="string"), p["events"]["view_cart"].update(steps=["home"]),
                               p["events"].pop("add_to_cart"), p.update(currency="USD", pii_param_names=["iban"]), p["items_required"].update(brand="string")))
    pairs = [(PLAN, other), (other, PLAN), (PLAN, drafts[0]["plan"]), (PLAN, PLAN)]
    got = node([{"kind": "learn", "steps": v} for v in visits] + [{"kind": "planDiff", "from": a, "to": b} for a, b in pairs])
    assert got[:3] == drafts and got[3:] == [plans.diff(a, b) for a, b in pairs]
