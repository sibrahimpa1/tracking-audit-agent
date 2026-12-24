"""End-to-end any-site audit with Playwright against the demo shop served over HTTP.
Skipped when Playwright or a Chromium isn't installed."""
import functools
import http.server
import json
import threading

import pytest

from conftest import ROOT


def test_sitewalk_over_http():
    pytest.importorskip("playwright")
    from trackaudit import walker
    try:
        chrome = walker.find_chrome()
    except walker.ChromeMissing:
        pytest.skip("no Chrome")
    if "headless-shell" in chrome:
        pytest.skip("Playwright needs a full Chromium here")
    from trackaudit.audit import audit
    from trackaudit.sitewalk import walk

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = json.loads((ROOT / "funnels" / "demo-shop.json").read_text())
        port = srv.server_address[1]
        for s in cfg["steps"]:
            s["url"] = s["url"].replace("127.0.0.1:8765", f"127.0.0.1:{port}")
        cap = walk(cfg, chrome=chrome)
    finally:
        srv.shutdown()
    rules = {(f["rule"], f["step"]) for f in audit(cap)["findings"]}
    assert ("consent_leak", "home") in rules and ("duplicate_event", "purchase") in rules and len(rules) == 8
