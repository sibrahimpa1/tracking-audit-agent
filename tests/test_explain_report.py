from trackaudit.explain import check
from trackaudit.report import build, load_capture

F = {"rule": "missing_param", "event": "begin_checkout", "detail": "x", "evidence": {"push": {"value": 49.9}}}
KNOWN = {"begin_checkout", "purchase"}


def test_explanation_checks():
    assert check("begin_checkout has no currency, so value is lost.", F, KNOWN) == []
    assert "does not name" in check("The checkout event has no currency.", F, KNOWN)[0]
    assert any("30%" in p for p in check("begin_checkout lacks currency; most stores lose 30% here.", F, KNOWN))
    assert any("checkout_complete" in p for p in check("begin_checkout and checkout_complete are broken.", F, KNOWN))
    assert any("words" in p for p in check("begin_checkout " + "word " * 95, F, KNOWN))


def test_report_uses_rule_text_when_model_text_fails():
    rep = build(load_capture())
    bad = [f for f in rep["findings"] if f["explanation_problems"]]
    assert [f["event"] for f in bad] == ["add_payment_info"]
    assert bad[0]["explanation"] == bad[0]["detail"]
    assert all(f["explanation_source"] == "replay" for f in rep["findings"] if not f["explanation_problems"])


def test_funnel_and_checklist():
    rep = build(load_capture())
    steps = {s["step"]: s for s in rep["funnel"]}
    assert "add_payment_info" not in steps["checkout"]["fired"]
    assert "addToCart" in steps["product"]["fired"]
    assert len(rep["checklist"]) == len(rep["findings"]) and rep["checklist"][0]["area"] == "Consent"


def test_site(tmp_path):
    import re
    from trackaudit.site import build as site
    html = site(build(load_capture()), tmp_path / "index.html").read_text()
    assert "Demo on synthetic data" in html and not re.search(r'<script[^>]+src=', html)
