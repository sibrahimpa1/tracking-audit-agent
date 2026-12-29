"""Build the full report: findings, explanations, funnel coverage and a GTM change checklist."""
from __future__ import annotations

import json
from pathlib import Path

from . import capi as capi_mod
from . import gtm as gtm_mod
from .audit import ROOT, SEVERITY, audit, health, load_plan, on_step, redact
from .compare import compare
from .explain import explain_all
from .har import check

AREA = {"capi_dedup": "Meta pixel / CAPI", "gtm_duplicate_tag": "Tags", "gtm_pii_param": "Data protection",
        "gtm_dead_trigger": "Triggers", "gtm_missing_tag": "Tags", "gtm_consent_setting": "Consent", "gtm_unused": "Housekeeping",
        "consent_leak": "Consent", "pii": "Data protection", "duplicate_event": "Triggers",
        "misnamed_event": "Events and triggers", "missing_event": "Tags", "missing_param": "Variables",
        "wrong_type": "Variables", "item_incomplete": "Data layer (site code)", "unplanned_param": "Variables",
        "event_name_format": "Events and triggers", "consent_signal": "Consent", "repeat_hit": "Tags", "meta_event_id": "Meta pixel / CAPI", "meta_consent": "Consent",
        "value_mismatch": "Variables", "blocked": "Browser"}


def funnel(capture: dict, plan: dict, findings: list) -> list:
    rows = []
    for step in capture["steps"]:
        fired = [p["event"] for p in step["dataLayer"] if p.get("event") and not str(p["event"]).startswith(("consent_", "gtm."))]
        expected = [e for e, spec in plan["events"].items() if on_step(step["step"], spec["steps"])]
        rows.append({"step": step["step"], "page": step["page"], "expected": expected, "fired": fired,
                     "hits": [{"en": h["en"], "consent": h["consent"]} for h in step["hits"]],
                     "problems": [f["id"] for f in findings if f["step"] == step["step"]]})
    return rows


def _timeline(step: dict) -> list:
    """Everything that happened on one step, in order: pushes, GA4 hits (with consent) and pixel events."""
    out = [{"kind": "consent" if str(p.get("event", "")).startswith("consent_") else "push", "name": p.get("event", "")}
           for p in step["dataLayer"] if p.get("event") and not str(p["event"]).startswith("gtm.")]
    out += [{"kind": "hit" if h["consent"] == "granted" else "hit_denied", "name": h["en"]} for h in step["hits"]]
    out += [{"kind": "pixel", "name": p["event_name"], "id": p.get("event_id")} for p in step.get("pixel", [])]
    return out


def checklist(findings: list) -> list:
    out = []
    for f in findings:
        out.append({"id": f["id"], "area": AREA.get(f["rule"], "Other"), "severity": f["severity"], "task": f["fix"], "done": False})
    return out


def build(capture: dict, explainer=None, fixed: dict | None = None, container: dict | None = None,
          server_events: list | None = None, plan: dict | None = None) -> dict:
    """Browser audit + explanations, plus (when given) the GTM container check, the Meta
    pixel/CAPI dedup check and a before/after comparison against a second capture."""
    plan = plan or load_plan()
    rep = check(capture, plan) if capture.get("traffic") else audit(capture, plan)  # real requests carry their own consent state
    explain_all(rep, capture, plan, explainer)
    if server_events is not None:
        meta = capi_mod.check(capture, server_events)
        for i, f in enumerate(meta["findings"], 1):
            f.update({"id": f"M-{i:02d}", "explanation": f["detail"], "explanation_source": "rule text", "explanation_problems": []})
        rep["meta"] = meta
        rep["findings"] += meta["findings"]
        rep["findings"].sort(key=lambda f: SEVERITY[f["severity"]])
        for s in SEVERITY:
            rep["counts"][s] = sum(f["severity"] == s for f in rep["findings"])
        rep["health"] = health(rep["counts"])
    if container is not None:
        rep["gtm"] = gtm_mod.check(container, capture, plan)
        gtm_mod.link_root_causes(rep["findings"], rep["gtm"])
    if fixed is not None:
        after = build(fixed, explainer, None, None, server_events)
        rep["compare"] = compare(rep, after)
    for f in rep["findings"]:
        spec = plan["events"].get(f["event"])
        if spec and "push" in f.get("evidence", {}):
            exp = {"event": f["event"]}
            for k, v in spec["params"].items():
                exp[k] = [{kk: f"<{vv}>" for kk, vv in plan["items_required"].items()}] if v == "items" else f"<{v}>"
            f["expected"] = exp
    rep["timeline"] = [{"step": s["step"], "events": _timeline(s)} for s in capture["steps"]]
    rep["funnel"] = funnel(capture, plan, rep["findings"])
    rep["checklist"] = checklist(rep["findings"]) + checklist(rep.get("gtm", {}).get("findings", []))
    rep["plan"] = plan
    rep["capture"] = redact(capture, plan)
    return rep


def build_demo(explainer=None) -> dict:
    """Everything the demo shows: browser capture, GTM export, CAPI log and the fixed shop."""
    return build(load_capture(), explainer, fixed=load_capture(ROOT / "recordings" / "captures-fixed.json"),
                 container=gtm_mod.load(), server_events=capi_mod.load_server())


def load_capture(path: Path = ROOT / "recordings" / "captures.json") -> dict:
    return json.loads(path.read_text())
