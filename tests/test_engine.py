"""The replay engine: it reproduces what Chrome recorded, and its two implementations agree."""
import copy
import json
import os
import random
import shutil
import subprocess

import pytest

from conftest import ROOT
from trackaudit import capi, consent, containers, gtm
from trackaudit.audit import audit, load_plan
from trackaudit.demo_orders import sessions
from trackaudit.preview import preview
from trackaudit.simulate import received, simulate

BASE, PLAN, SERVER, SESSIONS = containers.versions(gtm.load()), load_plan(), capi.load_server(), sessions()
VISITORS = [f"{r}/{c}" for r, c in consent.scenarios()]


# ------------------------------------------------------------------ against the browser
@pytest.mark.parametrize("shop,version", [("shop", 40), ("shop-fixed", 41)])
def test_replay_sends_exactly_what_chrome_recorded(shop, version):
    assert sorted(SESSIONS[shop]) == sorted(VISITORS)
    for visitor, cap in SESSIONS[shop].items():
        for was, now in zip(cap["steps"], simulate(BASE[version], cap)["steps"]):
            assert now["hits"] == was["hits"] and now["pixel"] == was["pixel"], (visitor, was["step"])


def test_the_demo_shops_run_this_engine_and_these_containers():
    engine = (ROOT / "trackaudit/web/engine.js").read_text(encoding="utf-8")
    for shop, version in (("shop", 40), ("shop-fixed", 41)):
        assert (ROOT / shop / "engine.js").read_text(encoding="utf-8") == engine
        text = (ROOT / shop / "gtm.js").read_text(encoding="utf-8")
        assert json.loads(text[text.index("{"):text.rindex(";")]) == BASE[version]


# ------------------------------------------------------------------ Python and JavaScript agree
def node(cases):
    exe = shutil.which("node")
    if not exe:
        assert not os.environ.get("CI"), "CI must have node: the browser engine would go untested"
        pytest.skip("no node")
    data = {"base": BASE, "sessions": SESSIONS, "plan": PLAN, "server": SERVER, "policy": consent.POLICY, "mix": consent.MIX, "cases": cases}
    r = subprocess.run([exe, str(ROOT / "tests" / "engine_cases.js")], input=json.dumps(data), capture_output=True, text=True, timeout=120, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def plain(x):
    return json.loads(json.dumps(x))


def test_simulation_lint_diff_and_dedup_agree():
    cases = [{"kind": "simulate", "version": v, "shop": s, "visitor": k} for v in BASE for s in SESSIONS for k in VISITORS]
    cases += [{"kind": "lint", "version": v, "shop": s} for v in BASE for s in SESSIONS]
    cases += [{"kind": "diff", "from": a, "to": b} for a in BASE for b in BASE]
    cases += [{"kind": "capi", "capture": SESSIONS[s][k]} for s in SESSIONS for k in VISITORS]
    for c, js in zip(cases, node(cases)):
        if c["kind"] == "simulate":
            py = [{k: s[k] for k in ("hits", "pixel", "blocked", "consent")} for s in simulate(BASE[c["version"]], SESSIONS[c["shop"]][c["visitor"]])["steps"]]
        elif c["kind"] == "lint":
            py = gtm.check(BASE[c["version"]], SESSIONS[c["shop"]]["EEA/accept"], PLAN)["findings"]
        elif c["kind"] == "diff":
            py = containers.diff(BASE[c["from"]], BASE[c["to"]])
        else:
            py = {k: v for k, v in capi.check(c["capture"], SERVER).items()}
        assert plain(py) == js, c.get("kind")


def broken(rnd):
    """A capture with random damage, the kind real sites and careless plugins produce."""
    cap = copy.deepcopy(SESSIONS["shop" if rnd.random() < .5 else "shop-fixed"]["EEA/accept"])
    odd = [None, "", "49,90", 0, -3, True, [], {}, "eur", "jane@example.com", "call +387 61 123 456", "061 123 456", "a%40b.test", ["x"], "ž", {"email": "x"}, 1795100120]
    for _ in range(rnd.randint(1, 6)):
        s = rnd.choice(cap["steps"])
        p = rnd.choice(s["dataLayer"])
        act = rnd.randrange(6)
        if act == 0:
            p[rnd.choice(["currency", "value", "items", "transaction_id", "page_title", "phone", "note"])] = rnd.choice(odd)
        elif act == 1 and len(p) > 1:
            p.pop(rnd.choice([k for k in p if k != "event"] or ["event"]))
        elif act == 2:
            s["dataLayer"].append(copy.deepcopy(p))
        elif act == 3:
            p["event"] = rnd.choice(["Purchase", "viewItem", "x y", "purchase", "gtm.click", "a" * 41, "add-to-cart", "view_promotion"])
        elif act == 4 and s["hits"]:
            s["hits"].append(dict(copy.deepcopy(rnd.choice(s["hits"])), consent=rnd.choice(["granted", "denied", "unknown"])))
        elif act == 5 and isinstance(p.get("items"), list) and p["items"] and isinstance(p["items"][0], dict):
            p["items"][0].pop(rnd.choice(list(p["items"][0]) or ["x"]), None)
    return cap


def test_the_plan_rules_agree_on_damaged_captures():
    rnd = random.Random(7)
    caps = [broken(rnd) for _ in range(150)]
    caps += [received(c) for c in caps[:60]]
    for cap, js in zip(caps, node([{"kind": "audit", "capture": c} for c in caps])):
        py = audit(cap, PLAN)
        assert plain({k: py[k] for k in ("findings", "counts", "health")}) == js


def random_edits(rnd, version):
    cv = BASE[version]["containerVersion"]
    tags, triggers = [t["tagId"] for t in cv["tag"]] + ["999"], [t["triggerId"] for t in cv["trigger"]]
    state = lambda: rnd.choice(["granted", "denied"])  # noqa: E731
    one = [lambda: {"do": "pause", "tag": rnd.choice(tags)}, lambda: {"do": "resume", "tag": rnd.choice(tags)}, lambda: {"do": "wait", "tag": rnd.choice(tags[:-1])},
           lambda: {"do": "listen", "trigger": rnd.choice(triggers), "event": rnd.choice(["addToCart", "purchase", "begin_checkout", "no such"])},
           lambda: {"do": "unmap", "tag": "6", "param": "user_email"}, lambda: {"do": "send", "event": rnd.choice(["add_payment_info", "purchase", "view_cart"])},
           lambda: {"do": "default", "region": rnd.choice(["EEA", "US-CA", "US", "*"]), "analytics_storage": state(), "ad_storage": state()},
           lambda: {"do": "gpc", "on": rnd.random() < .5}, lambda: {"do": "tidy"}]
    return [rnd.choice(one)() for _ in range(rnd.randint(1, 5))]


def test_drafts_and_previews_agree():
    rnd = random.Random(11)
    cases = [{"kind": "draft", "version": v, "shop": "shop" if v == 40 else "shop-fixed", "edits": random_edits(rnd, v),
              "policy": {r: rnd.choice(consent.POLICIES) for r in consent.REGIONS}} for v in list(BASE) * 20]
    good = 0
    for c, js in zip(cases, node(cases)):
        try:
            draft = containers.apply(BASE[c["version"]], c["edits"])
        except containers.BadEdit as e:
            assert js == {"bad": str(e)}
            continue
        good += 1
        assert plain(draft) == js["draft"] and plain(containers.diff(BASE[c["version"]], draft)) == js["diff"]
        assert plain(preview(BASE[c["version"]], draft, SESSIONS[c["shop"]], PLAN, SERVER, c["policy"])) == js["preview"], c["edits"]
    assert good > 40


# ------------------------------------------------------------------ what a preview tells you
def look(edits, version=43, policy=None):
    return preview(BASE[version], containers.apply(BASE[version], edits), SESSIONS["shop" if version == 40 else "shop-fixed"], PLAN, SERVER, policy)


def test_the_agency_release_is_stopped():
    r = preview(BASE[41], BASE[42], SESSIONS["shop-fixed"], PLAN, SERVER)
    assert not r["safe"] and [f["key"] for f in r["introduced"]] == ["duplicate_event:purchase:purchase"]
    assert r["after"]["purchases_per_100"] == pytest.approx(2 * r["before"]["purchases_per_100"], abs=.2)


def test_regional_defaults_win_back_orders_but_must_honour_gpc():
    california = {"do": "default", "region": "US-CA", "analytics_storage": "granted", "ad_storage": "granted"}
    r = look([california])
    assert not r["safe"] and {(x["visitor"], x["vendor"]) for x in r["new_leaks"]} == {("US-CA/gpc", "meta")}
    fixed = look([california, {"do": "gpc", "on": True}])
    assert fixed["safe"] and fixed["after"]["purchases_per_100"] > fixed["before"]["purchases_per_100"]


def test_the_same_default_in_europe_is_a_leak():
    r = look([{"do": "default", "region": "EEA", "analytics_storage": "granted", "ad_storage": "denied"}])
    assert not r["safe"] and {x["visitor"] for x in r["new_leaks"]} >= {"EEA/none", "EEA/reject"}


def test_pausing_the_purchase_tag_is_stopped():
    r = look([{"do": "pause", "tag": "7"}])
    assert not r["safe"] and r["after"]["purchases_per_100"] == 0


def test_listening_for_the_wrong_name_reaches_ga4_again():
    r = look([{"do": "listen", "trigger": "12", "event": "addToCart"}], 40)
    assert "missing_event:product:add_to_cart" in {f["key"] for f in r["fixed"]}


def test_edits_never_touch_the_base():
    before = json.dumps(BASE[40])
    containers.apply(BASE[40], containers.FIXES)
    assert json.dumps(BASE[40]) == before


def test_what_the_replay_leaves_out_is_named():
    c = copy.deepcopy(BASE[43])
    c["containerVersion"]["tag"].append({"tagId": "70", "name": "Ads", "type": "awct", "firingTriggerId": ["15"]})
    c["containerVersion"]["trigger"].append({"triggerId": "71", "name": "Scroll", "type": "SCROLL_DEPTH"})
    assert preview(BASE[43], c, SESSIONS["shop-fixed"], PLAN, SERVER)["not_simulated"] == ["tag Ads (awct)", "trigger Scroll (SCROLL_DEPTH)"]


# ------------------------------------------------------------------ consent
def test_an_accept_only_audit_misses_the_leaks():
    old = simulate(BASE[40], SESSIONS["shop"]["EEA/reject"])
    j = consent.judge(old, "opt-in")
    assert {x["event"] for x in j["meta"]["leaks"]} == {"ViewContent", "AddToCart", "Purchase"} and len(j["ga4"]["leaks"]) == 5
    new = consent.judge(simulate(BASE[41], SESSIONS["shop-fixed"]["EEA/reject"]), "opt-in")
    assert new["ga4"]["sent"] == new["meta"]["sent"] == 0 and not new["ga4"]["losses"]


@pytest.mark.parametrize("policy,answer,gpc,ga4,meta", [
    ("opt-in", {}, False, False, False), ("opt-in", {"analytics_storage": "granted", "ad_storage": "denied"}, False, True, False),
    ("opt-out", {}, False, True, True), ("opt-out", {}, True, True, False), ("opt-out", {"analytics_storage": "denied", "ad_storage": "denied"}, False, False, False),
    ("notice", {}, True, True, True), ("notice", {"ad_storage": "denied"}, False, True, False)])
def test_what_each_policy_allows(policy, answer, gpc, ga4, meta):
    assert (consent.allowed(policy, "ga4", answer, gpc), consent.allowed(policy, "meta", answer, gpc)) == (ga4, meta)


def test_the_visitor_mix_adds_up():
    assert sum(s for cs in consent.MIX.values() for s in cs.values()) == pytest.approx(1)


# ------------------------------------------------------------------ captures from other sites
def test_gtm_and_gtag_pushes_are_read():
    from trackaudit.sitewalk import normalise
    raw = [{"event": "gtm.js", "gtm.start": 1}, {"0": "consent", "1": "update", "2": {"analytics_storage": "granted"}}, {"0": "event", "1": "purchase", "2": {"value": 5}},
           {"0": "config", "1": "G-1"}, None, "x", [1]]
    out = normalise(raw)
    assert [p.get("event") for p in out] == ["gtm.js", "consent_update", "purchase"] and out[2]["value"] == 5
    cap = {"steps": [{"step": "other", "page": "p", "dataLayer": out, "hits": []}]}
    assert not [f for f in audit(cap, PLAN)["findings"] if f["event"].startswith(("gtm.", "consent_"))]
