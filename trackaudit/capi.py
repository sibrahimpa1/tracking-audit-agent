"""Meta pixel + Conversions API deduplication check.

Meta deduplicates a browser event and a server event only when both carry the same
event_name and the same event_id. This module pairs the pixel events captured in the browser
with the server events from the CAPI log and says, per event, whether Meta will count it once.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_server(path: Path = ROOT / "recordings" / "capi_events.json") -> list:
    return json.loads(path.read_text())["events"]


def check(capture: dict, server: list) -> dict:
    browser = [{**p, "step": s["step"]} for s in capture["steps"] for p in s.get("pixel", [])]
    rows, findings = [], []
    used, pairs = set(), {}
    for n, b in enumerate(browser):  # equal IDs first, so an event without one can't take another's partner
        i = next((i for i, e in enumerate(server) if i not in used and (e["event_name"], e["event_id"]) == (b["event_name"], b["event_id"])), None)
        if i is not None:
            used.add(i)
            pairs[n] = i
    for n, b in enumerate(browser):
        match = pairs.get(n)
        if match is not None:
            rows.append({"event": b["event_name"], "step": b["step"], "browser_id": b["event_id"],
                         "server_id": server[match]["event_id"], "status": "deduplicated"})
            continue
        other = next((i for i, e in enumerate(server) if i not in used and e["event_name"] == b["event_name"]), None)
        if other is not None:
            used.add(other)
            sid = server[other]["event_id"]
            if not b["event_id"]:
                status, why, fix = ("counted twice", f"The browser {b['event_name']} has no eventID, so Meta cannot match it to the server event '{sid}'.",
                                    f"Pass {{eventID: '{sid}'}} (the same ID the server sends) as the fourth argument to fbq('track', '{b['event_name']}').")
            else:
                status, why, fix = ("counted twice", f"The browser sends eventID '{b['event_id']}' and the server sends '{sid}'. They differ, so Meta keeps both.",
                                    f"Generate one ID per {b['event_name']} and send it from both sides (e.g. the server's '{sid}' format).")
            rows.append({"event": b["event_name"], "step": b["step"], "browser_id": b["event_id"], "server_id": sid, "status": status})
            findings.append({"rule": "capi_dedup", "severity": "critical" if b["event_name"] == "Purchase" else "high",
                             "step": b["step"], "event": b["event_name"],
                             "title": f"Meta {b['event_name']} is counted twice (pixel + CAPI)",
                             "detail": why, "fix": fix,
                             "evidence": {"pixel": {k: b[k] for k in ("event_name", "event_id")}, "server": server[other]}})
        else:
            rows.append({"event": b["event_name"], "step": b["step"], "browser_id": b["event_id"], "server_id": None,
                         "status": "browser only"})
    for i, e in enumerate(server):
        if i not in used:
            rows.append({"event": e["event_name"], "step": "-", "browser_id": None, "server_id": e["event_id"], "status": "server only"})
    return {"rows": rows, "findings": findings}
