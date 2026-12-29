"""Purchases against orders, every half hour: a sequential test that says when GA4 started to count
too many or too few, without waiting for the nightly audit.

Each slot has the orders GA4 should have seen (analytics consent given) and the purchases it
counted. Two running sums (CUSUM) collect the evidence that purchases arrive at 1.6 times or at half
the normal rate. A quiet stretch pulls a sum back to zero, so one odd slot is not an alarm, and a real
break can't hide in a small shop: it only takes more slots to show. The moment a sum last left zero is
the estimate of when the problem began.
"""
from __future__ import annotations

import math

NORMAL = .98          # of consented orders reach the thank-you page
UP, DOWN = 1.6, .5    # the rates worth an alarm
LIMIT = 7.0           # evidence needed; see tests/test_watch.py for the false alarm rate
SLOT = 1800


def _evidence(expected: float, counted: int, rate: float) -> float:
    """Log-likelihood ratio for a Poisson count at rate times the normal mean."""
    return counted * math.log(rate) - expected * NORMAL * (rate - 1)


def scan(slots: list) -> list:
    """slots: [{at, expected, counted}] in time order. Returns the incidents, oldest first."""
    out, now, sums, since, back, back_at = [], None, {"over": 0.0, "under": 0.0}, {}, 0.0, None
    for s in slots:
        e, k = s["expected"], s["counted"]
        if now is None:
            for kind, rate in (("over", UP), ("under", DOWN)):
                if sums[kind] == 0:
                    since[kind] = s["at"]
                sums[kind] = max(0.0, sums[kind] + _evidence(e, k, rate))
                if sums[kind] == 0:
                    since.pop(kind, None)
            kind = max(sums, key=sums.get)
            if sums[kind] >= LIMIT:
                now = {"kind": kind, "from": since[kind], "seen": s["at"] + SLOT, "to": None, "expected": 0, "counted": 0}
                for p in slots:  # everything since it began belongs to it
                    if now["from"] <= p["at"] <= s["at"]:
                        now["expected"] += p["expected"]
                        now["counted"] += p["counted"]
                back, back_at = 0.0, None
                out.append(now)
        else:  # the reverse test: evidence that the rate is normal again
            step = -_evidence(e, k, UP if now["kind"] == "over" else DOWN)
            if back == 0:
                back_at = s["at"]
            back = max(0.0, back + step)
            now["expected"] += e
            now["counted"] += k
            if back >= LIMIT:
                now["to"] = back_at
                for p in slots:  # the slots after the recovery are not part of it
                    if back_at <= p["at"] <= s["at"]:
                        now["expected"] -= p["expected"]
                        now["counted"] -= p["counted"]
                now, sums, since = None, {"over": 0.0, "under": 0.0}, {}
    return out


def headline(i: dict) -> str:
    ratio = i["counted"] / i["expected"] if i["expected"] else 0
    return f"GA4 counts {ratio:.1f} purchases per order" if i["kind"] == "over" else "GA4 gets no purchases" if not i["counted"] else f"GA4 misses {1 - ratio:.0%} of purchases"
