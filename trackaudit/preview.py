"""What a container change would do, before it is published: replay every recorded session through
the current container and the draft, and compare what GA4 and Meta would receive."""
from __future__ import annotations

from . import capi, gtm
from .audit import audit, health
from .consent import MIX, POLICY, judge
from .simulate import received, simulate, unsupported

SEVERITIES = ("critical", "high", "medium", "low")


def key(f: dict) -> str:
    return f"{f['rule']}:{f['step']}:{f['event']}"


def outcome(container: dict, sessions: dict, plan: dict, server=None, policy=None, reference="EEA/accept") -> dict:
    policy = policy or POLICY
    runs = {k: simulate(container, s) for k, s in sessions.items()}
    ref = runs.get(reference) or next(iter(runs.values()))
    rep = audit(received(ref), plan)
    found = rep["findings"] + (capi.check(ref, server)["findings"] if server is not None else [])
    leaks, losses = [], []
    for k, run in runs.items():
        for vendor, j in judge(run, policy.get(run["region"], "opt-in")).items():
            leaks += [{"visitor": k, "vendor": vendor, **x} for x in j["leaks"]]
            losses += [{"visitor": k, "vendor": vendor, **x} for x in j["losses"]]
    share = {k: MIX.get(k.split("/")[0], {}).get(k.split("/")[1], 0) for k in runs}
    total = sum(share.values()) or 1
    counted = sum(share[k] * sum(h["en"] == "purchase" for s in run["steps"] for h in s["hits"]) for k, run in runs.items()) / total
    counts = {s: sum(f["severity"] == s for f in found) for s in SEVERITIES}
    return {"health": health(counts), "findings": [{"key": key(f), "severity": f["severity"], "title": f["title"]} for f in found],
            "leaks": leaks, "losses": losses, "purchases_per_100": round(100 * counted, 1),
            "hits": [[s["step"], h["en"], h["tag"], h["consent"]] for s in ref["steps"] for h in s["hits"]],
            "lint": [{"key": f"{f['rule']}:{f['title']}", "severity": f["severity"], "title": f["title"]} for f in gtm.check(container, ref, plan)["findings"]]}


def compare(before: dict, after: dict) -> dict:
    b, a = {f["key"]: f for f in before["findings"]}, {f["key"]: f for f in after["findings"]}
    introduced = [f for k, f in a.items() if k not in b]
    old = {(x["visitor"], x["vendor"], x["step"], x["event"]) for x in before["leaks"]}
    new_leaks = [x for x in after["leaks"] if (x["visitor"], x["vendor"], x["step"], x["event"]) not in old]
    return {"fixed": [f for k, f in b.items() if k not in a], "introduced": introduced, "open": [f for k, f in a.items() if k in b], "new_leaks": new_leaks,
            "safe": not new_leaks and not any(f["severity"] in ("critical", "high") for f in introduced)}


def preview(current: dict, draft: dict, sessions: dict, plan: dict, server=None, policy=None) -> dict:
    before, after = (outcome(c, sessions, plan, server, policy) for c in (current, draft))
    left, live = unsupported(draft), unsupported(current)
    out = {"before": before, "after": after, **compare(before, after), "not_simulated": left, "unchecked": [x for x in left if x not in live]}
    return {**out, "safe": out["safe"] and not out["unchecked"]}  # nothing is safe because it could not be replayed
