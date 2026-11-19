"""Build the full report: findings, explanations, funnel coverage and a GTM change checklist."""
from __future__ import annotations

import json
from pathlib import Path

from .audit import ROOT, audit, load_plan
from .explain import explain_all

AREA = {"consent_leak": "Consent", "pii": "Data protection", "duplicate_event": "Triggers",
        "misnamed_event": "Events and triggers", "missing_event": "Tags", "missing_param": "Variables",
        "wrong_type": "Variables", "item_incomplete": "Data layer (site code)", "unplanned_param": "Variables",
        "event_name_format": "Events and triggers"}


def funnel(capture: dict, plan: dict, findings: list) -> list:
    rows = []
    for step in capture["steps"]:
        fired = [p["event"] for p in step["dataLayer"] if p.get("event") and not p["event"].startswith("consent_")]
        expected = [e for e, spec in plan["events"].items() if step["step"] in spec["steps"]]
        rows.append({"step": step["step"], "page": step["page"], "expected": expected, "fired": fired,
                     "hits": [{"en": h["en"], "consent": h["consent"]} for h in step["hits"]],
                     "problems": [f["id"] for f in findings if f["step"] == step["step"]]})
    return rows


def checklist(findings: list) -> list:
    out = []
    for f in findings:
        out.append({"id": f["id"], "area": AREA.get(f["rule"], "Other"), "severity": f["severity"], "task": f["fix"], "done": False})
    return out


def build(capture: dict, explainer=None) -> dict:
    plan = load_plan()
    rep = audit(capture, plan)
    explain_all(rep, capture, plan, explainer)
    rep["funnel"] = funnel(capture, plan, rep["findings"])
    rep["checklist"] = checklist(rep["findings"])
    rep["plan"] = plan
    rep["capture"] = capture
    return rep


def load_capture(path: Path = ROOT / "recordings" / "captures.json") -> dict:
    return json.loads(path.read_text())
