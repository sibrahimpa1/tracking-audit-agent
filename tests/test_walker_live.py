"""Runs the real headless-browser capture when a Chrome is available and checks it matches
the committed recording event for event."""
import pytest

from trackaudit.report import load_capture


def chrome_or_skip():
    from trackaudit import walker
    try:
        return walker.find_chrome()
    except walker.ChromeMissing:
        pytest.skip("no Chrome on this machine")


def test_live_capture_matches_recording():
    chrome_or_skip()
    from trackaudit.walker import capture
    live, rec = capture(), load_capture()
    ev = lambda c: [[p.get("event") for p in s["dataLayer"]] for s in c["steps"]]
    hits = lambda c: [[(h["en"], h["consent"]) for h in s["hits"]] for s in c["steps"]]
    assert ev(live) == ev(rec) and hits(live) == hits(rec)
