"""The app in a browser: every view and old address renders, and the main flows do what they say.
The browser part is skipped when Playwright or Chrome isn't installed."""
import contextlib
import copy
import json
import os
import re

import pytest

from trackaudit.site import build, payload


@pytest.fixture(scope="module")
def data():
    return payload()


def test_nothing_is_loaded_from_elsewhere_and_only_known_scripts_run(tmp_path, data):
    html = build(tmp_path / "index.html", data).read_text(encoding="utf-8")
    csp = re.search(r'Content-Security-Policy" content="([^"]+)"', html).group(1)
    assert "default-src 'none'" in csp and csp.count("'sha256-") == 2 and "unsafe-inline" not in csp.split("style-src")[0]
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=[\"']?(https?:)?//", html) and "/*DATA*/" not in html and "/*APP*/" not in html
    assert "https://github.com/sibrahimpa1/tracking-audit-agent" in html and "Demo data" in html


def test_captured_text_cannot_leave_the_data_block(tmp_path, data):
    bad = copy.deepcopy(data)
    bad["sessions"]["shop"]["EEA/accept"]["steps"][0]["title"] = "</script><script>alert(1)</script>"
    html = build(tmp_path / "x.html", bad).read_text(encoding="utf-8")
    assert "<script>alert(1)" not in html and html.count("</script>") == 3


@contextlib.contextmanager
def opened(path, width=1400, height=900):
    pw = pytest.importorskip("playwright.sync_api")
    from trackaudit import walker
    try:
        chrome = walker.find_chrome()
    except walker.ChromeMissing:
        pytest.skip("no Chrome")
    with pw.sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"] if os.environ.get("CHROME_NO_SANDBOX") == "1" else [])
        try:
            page, errors = b.new_page(viewport={"width": width, "height": height}), []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(path.as_uri())
            yield page
            assert not errors, errors
        finally:
            b.close()


ROUTES = {"overview": "overview", "findings": "session", "finding/F-03": "session", "finding/G-01": "container", "timeline": "session", "funnel": "session", "meta": "session", "checklist": "session",
          "gtm": "container", "compare": "monitor", "monitoring": "monitor", "plan": "settings/plan", "admin": "settings/jobs", "session": "session", "consent": "consent", "container": "container",
          "revenue": "revenue", "monitor": "monitor", "settings/access": "settings/access", "settings/integrations": "settings/integrations", "settings/audit": "settings/audit",
          "settings/logs": "settings/logs", "settings/schedule": "settings/schedule", "nope": "overview", "%E0%A4%A": "overview", "container?edits=[{]": "container", "container?view=changes": "container", "container?change=C-4": "container", "container?change=nope": "container", "settings/constructor": "settings/plan"}


@pytest.mark.parametrize("width,height", [(1400, 900), (1024, 768), (390, 844)])
def test_every_address_opens_without_sideways_scroll(tmp_path, data, width, height):
    with opened(build(tmp_path / "i.html", data), width, height) as page:
        for old, new in ROUTES.items():
            page.evaluate("h => { location.hash = h; }", old)
            page.wait_for_function("n => location.hash.slice(1).split('?')[0] === n", arg=new, timeout=5000)
            assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0, (old, width)
            assert len(page.inner_text("#app")) > 100, old


def test_hostile_values_stay_text(tmp_path, data):
    bad = copy.deepcopy(data)
    evil = "<img src=x onerror=\"window.hit=1\">'\"&"
    for s in bad["sessions"].values():
        for p in (p for st in s["EEA/accept"]["steps"] for p in st["dataLayer"]):
            p["page_title"] = evil
            if p.get("event") == "view_item":
                p["event"] = evil
    for v in bad["containers"].values():
        for t in v["containerVersion"]["tag"]:
            t["name"] += evil
    with opened(build(tmp_path / "i.html", bad)) as page:
        for h in ("session", "session?list=issues", "consent", "container", "monitor", "revenue"):
            page.evaluate("h => { location.hash = h; }", h)
            page.wait_for_timeout(80)
            for i in range(min(12, page.locator("tr.ev button").count())):
                page.locator("tr.ev button").nth(i).evaluate("e => e.click()")
        assert page.evaluate("window.hit === undefined") and page.query_selector("#app img") is None


def read(download):
    with open(download.value.path(), encoding="utf-8") as f:
        return f.read()


def go(page, address, wait):
    page.evaluate("h => { location.hash = h; }", address)
    page.wait_for_selector(wait)


def test_session_and_container_flows(tmp_path, data):
    with opened(build(tmp_path / "i.html", data)) as page:
        text = lambda sel="#app": page.inner_text(sel)  # noqa: E731
        # an old issue address opens the issue, in view
        go(page, "finding/F-03", "tr.on")
        assert "FH-10482" in text(".side") and page.evaluate("document.querySelector('tr.on').getBoundingClientRect().bottom < innerHeight")
        # personal data is flagged and masked
        page.locator("tr.ev:has-text('add_shipping_info') button").first.click()
        assert "personal data" in text(".side").lower() and not re.search(r"\w@\w", text())
        page.keyboard.press("ArrowDown")
        assert page.locator("tr.on").count() == 1
        page.fill("input[type=search]", "purchase")
        assert page.evaluate("document.activeElement.type") == "search" and page.locator("tr.ev").count() >= 3
        page.fill("input[type=search]", "zzz")
        page.click("text=Clear the filters")
        page.select_option("[data-on=choice]", "reject")
        assert "sent without consent" in text(".pane").lower()
        # fix, undo, redo, and open the same draft from its address
        go(page, "container?base=40", ".verdict")
        page.click("text=Fix all")
        assert text(".verdict") == "Safe to publish" and "Problems 1" in text() and "Fix in the site" in text()  # the event nobody pushes
        link = page.evaluate("location.hash")
        page.click("text=Undo")
        page.click("text=Redo")
        assert page.evaluate("location.hash") == link
        go(page, "monitor", ".gantt")
        go(page, link, ".verdict")
        assert text(".verdict") == "Safe to publish"
        with page.expect_download() as d:
            page.click("text=Download for GTM")
        assert any(t.get("paused") for t in json.loads(read(d))["containerVersion"]["tag"])
        # the agency release, opened as a file; then a file that is no container
        go(page, "container?base=41", ".verdict.same")
        (tmp_path / "42.json").write_text(json.dumps(data["containers"][42]))
        (tmp_path / "bad.json").write_text('{"containerVersion": 3}')
        page.set_input_files("input[type=file]", str(tmp_path / "42.json"))
        page.wait_for_selector(".verdict.no")
        page.set_input_files("input[type=file]", str(tmp_path / "bad.json"))
        page.wait_for_selector("#say:has-text('not a GTM container')")
        assert text(".verdict") == "Don't publish"


def test_a_recording_from_another_site(tmp_path, data):
    from conftest import ROOT
    har = ROOT / "samples" / "fernhill.har"
    with opened(build(tmp_path / "i.html", data)) as page:
        text = lambda sel="#app": page.inner_text(sel)  # noqa: E731
        go(page, "overview", ".trend")
        # a file that is no recording says so and leaves the dialog open
        (tmp_path / "bad.har").write_text("{}")
        page.click("[data-act=audit]")
        page.set_input_files("dialog input[type=file]", str(tmp_path / "bad.har"))
        page.wait_for_selector("dialog [role=alert]")
        assert "not a HAR file" in text("dialog")
        page.keyboard.press("Escape")
        page.wait_for_selector("dialog", state="detached")
        assert page.evaluate("document.activeElement.dataset.k") == "audit"
        # the real one opens in the event flow, with personal data masked
        page.click("[data-act=audit]")
        page.set_input_files("dialog input[type=file]", str(har))
        page.wait_for_selector(".lane")
        assert "fernhill.example, 5 pages" in text() and page.locator(".lane").count() == 5 and page.query_selector("[data-on=region]") is None
        page.locator("tr.ev:has-text('Purchase')").first.locator("button").first.click()
        assert "sent while ad consent was denied" in text(".side") and "no event ID" in text(".side")
        page.click("[data-act=list][data-v=issues]")
        assert page.locator("tr.ev").count() == 10 and not re.search(r"\w@\w", text())
        # other pages leave it open, a reload can't keep it, and there is a way back
        go(page, "consent", ".matrix")
        go(page, "session", ".split")
        assert "fernhill.example" in text()
        page.reload()
        assert "Open the file again" in text()
        page.click("text=Back to the demo")
        page.wait_for_selector("[data-on=region]")
        go(page, "session?from=sample&list=issues", ".split")
        assert "sample visit" in text() and page.locator("tr.ev").count() == 10


def test_a_hostile_recording_stays_text_and_matches_the_service(tmp_path, data):
    import json
    from conftest import ROOT
    from trackaudit.audit import load_plan
    from trackaudit.har import audit_har
    har = json.loads((ROOT / "samples" / "fernhill.har").read_text(encoding="utf-8"))
    bad = "<img src=x onerror=window.hacked=1>" + "W" * 300
    text = json.dumps(har).replace("Linen apron", bad).replace("en=view_cart", "en=%3Cimg%20src%3Dx%20onerror%3Dwindow.hacked%3D1%3E" + "W" * 80)
    (tmp_path / "bad.har").write_text(text, encoding="utf-8")
    want = audit_har(json.loads(text), load_plan())
    with opened(build(tmp_path / "i.html", data)) as page:
        go(page, "overview", ".trend")
        page.click("[data-act=audit]")
        page.set_input_files("dialog input[type=file]", str(tmp_path / "bad.har"))
        page.wait_for_selector(".lane")
        for width in (1400, 1024, 390):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        assert page.evaluate("window.hacked === undefined && !document.querySelector('#app img')")
        page.set_viewport_size({"width": 1400, "height": 900})
        page.click("[data-act=list][data-v=issues]")
        shown = page.locator("tr.ev .link").all_inner_texts()
        assert sorted(t.lower() for t in shown) == sorted(f["title"].lower() for f in want["findings"])


def test_revenue_and_monitor_flows(tmp_path, data):
    from trackaudit.service import demo_run
    recon = demo_run().s.list("recon")
    with opened(build(tmp_path / "i.html", data)) as page:
        go(page, "revenue", ".bridge")
        for tool in ("meta", "ga4"):
            page.click(f"[data-act=tool][data-v={tool}]")
            assert f"€{round(sum(r['ledger'][tool]['reported'] for r in recon) / 100):,}" in page.inner_text(".bridge tbody tr:last-child")
        page.click("[data-k='cause-duplicate']")
        n = int(re.search(r"Orders ([\d,]+)", page.inner_text(".block h2")).group(1).replace(",", ""))
        with page.expect_download() as d:
            page.click("[data-act=refunds]")
        assert len(read(d).splitlines()) == n
        with page.expect_download() as d:
            page.click("[data-act=csv]")
        assert len(read(d).splitlines()) == n + 1
        page.click("[data-act=day][data-v='2']")
        assert "No orders match" in page.inner_text("#app")
        go(page, "monitor", ".gantt")
        page.click("[data-k=flag-42]")
        assert "agency copy" in page.inner_text(".side") and "Fri 4 Dec" in page.inner_text(".side")


def test_a_change_goes_through_review(tmp_path, data):
    with opened(build(tmp_path / "i.html", data)) as page:
        text = lambda sel="#app": page.inner_text(sel)  # noqa: E731
        go(page, "overview", ".hero")
        page.click("text=Review the change")
        page.wait_for_selector(".side >> text=Regional consent defaults")
        # sending it back needs a reason; the author can't approve; someone with the right can
        page.click("[data-k=sendback]")
        assert "Say why" in text("#say") and "Waits for approval" in text(".side")
        page.select_option("[data-on=user]", "kofi")
        assert "Someone else has to approve" in text(".side") and page.locator("[data-k=approve]").count() == 0
        page.select_option("[data-on=user]", "hana")
        assert "Ines Moreau or Ravi" in text(".side") and page.locator("[data-k=approve]").count() == 0
        page.select_option("[data-on=user]", "ines")
        page.fill("[data-k=note]", "Agreed with legal <b>")
        page.click("[data-k=approve]")
        assert "agreed with legal <b>" in text(".side").lower() and "Approved" in text(".side")
        with page.expect_download() as d:
            page.click("[data-k=export]")
        assert "US-CA" in read(d)
        # a new one from the editor
        page.click("[data-act=mode][data-v=edit]")
        page.locator("[data-act=edit]").first.click()
        page.click("[data-k=propose]")
        assert "Name the change" in text("#say")
        page.fill("[data-k=title]", "Pause one tag")
        page.click("[data-k=propose]")
        page.wait_for_selector(".side >> text=Pause one tag")
        assert "this breaks something" in text(".side") and page.locator("[data-k=approve]").count() == 0 and page.evaluate("location.hash").endswith("change=C-5")
        page.click("[data-k=withdraw]")
        assert "Withdrawn" in text(".side")


def test_editing_the_plan_shows_its_effect_and_reaches_the_audits(tmp_path, data):
    from conftest import ROOT
    with opened(build(tmp_path / "i.html", data)) as page:
        text = lambda sel="#app": page.inner_text(sel)  # noqa: E731
        go(page, "settings/plan", ".rowed")
        page.click("[data-k=ev-begin_checkout]")
        page.click(".side [aria-label='Remove currency']")
        assert "begin_checkout: currency removed" in text(".draft") and "has no 'currency'" in text(".draft")
        page.fill("[data-k=addParam]", "bad name")
        page.keyboard.press("Enter")
        assert "Letters" in text("#say") and page.locator(".params > div").count() == 2
        page.click("[data-k=savePlan]")
        assert "Version 2" in text() and page.locator(".draft").count() == 0
        go(page, "session?list=issues&night=6", ".split")
        assert "begin_checkout" not in text(".pane")
        # someone without the right only reads
        go(page, "settings/plan", ".rowed")
        page.select_option("[data-on=user]", "kofi")
        assert page.locator("[data-k=addEvent], [aria-label^='Remove ']").count() == 0 and page.locator(".side select").first.is_disabled()
        page.select_option("[data-on=user]", "ines")
        # a draft for another site, judged on its own recording
        page.set_input_files("[data-on=learn]", str(ROOT / "samples" / "fernhill.har"))
        page.wait_for_selector(".draft")
        assert "fernhill.example" in text(".pane") and page.locator("[data-k=savePlan]").count() == 0
        with page.expect_download() as d:
            page.click("[data-act=planFile]")
        assert json.loads(read(d))["events"]["purchase"]["once_per"] == "transaction_id"
        page.click("[data-k=dropPlan]")
        assert "Version 2" in text()


def test_accepting_a_ticket_and_the_purchase_watch(tmp_path, data):
    with opened(build(tmp_path / "i.html", data)) as page:
        text = lambda sel="#app": page.inner_text(sel)  # noqa: E731
        go(page, "monitor", ".gantt")
        page.click("[data-act=status][data-v=open]")
        page.locator("tr.ev button").first.click()
        page.click("[data-k=accept]")
        page.click("[data-k=accepted]")
        assert "Say why" in text("#say")
        page.fill("[data-k=reason]", "Fixed in the January release")
        page.click("[data-k=accepted]")
        assert "Fixed in the January release" in text(".side") and "Accepted until 2027-01-31" in text(".side")
        go(page, "revenue", ".watch")
        assert page.locator(".band").count() == 2 and "Noticed after 3.5 hours" in text(".watch")
        page.click(".caught button")
        page.wait_for_selector(".side >> text=Not reviewed")
