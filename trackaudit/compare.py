"""Before/after: audit two captures of the same funnel and say what was fixed, what is still
open and what is new. Findings are matched on rule + step + event, not on their IDs."""
from __future__ import annotations


def key(f: dict) -> str:
    return f"{f['rule']}:{f['step']}:{f['event']}"


def compare(before: dict, after: dict) -> dict:
    b = {key(f): f for f in before["findings"]}
    a = {key(f): f for f in after["findings"]}
    return {"health_before": before["health"], "health_after": after["health"],
            "fixed": [b[k] for k in b if k not in a], "open": [b[k] for k in b if k in a],
            "new": [a[k] for k in a if k not in b]}
