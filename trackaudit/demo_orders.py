"""The synthetic shop's orders for the demo week, and what GA4 and Meta counted for them.

Nothing here decides how much is counted twice. Each order gets a time, a region and a consent
choice; the container and site that were live at that time are replayed for that visitor, and the
hits that replay sends are the purchases GA4 and Meta have. Seeded, so every run is the same."""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

from . import containers, gtm
from .consent import MIX
from .simulate import simulate

ROOT = Path(__file__).resolve().parent.parent
PER_DAY = [212, 198, 205, 221, 240, 263, 187]
BASKET = [(4990, .55), (1800, .45), (3450, .35), (1800, .2), (4990, .12)]
SHIPPING = 490
REFERENCE = "FH-10482"
ANSWERS = {"accept": {"analytics_storage": "granted", "ad_storage": "granted"}, "analytics": {"analytics_storage": "granted", "ad_storage": "denied"},
           "reject": {"analytics_storage": "denied", "ad_storage": "denied"}, "none": {}, "gpc": {}}


@lru_cache(maxsize=1)
def sessions() -> dict:
    return json.loads((ROOT / "recordings" / "sessions.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def sent(version: int, visitor: str) -> tuple:
    """(GA4 transaction IDs, Meta event IDs) one order of this visitor leaves behind."""
    site = "shop" if version == 40 else "shop-fixed"
    run = simulate(containers.versions(gtm.load())[version], sessions()[site][visitor])
    ga4 = tuple(h["params"]["transaction_id"] for s in run["steps"] for h in s["hits"] if h["en"] == "purchase")
    pixel = tuple(p["event_id"] for s in run["steps"] for p in s["pixel"] if p["event_name"] == "Purchase")
    # the old site's server reported every order; the fixed one only those with ad consent
    server = (f"order_{REFERENCE}",) if version == 40 or ANSWERS[visitor.split("/")[1]].get("ad_storage") == "granted" else ()
    return ga4, pixel, server


def generate(day0: float, live) -> dict:
    """live(ts) is the container version published at that time. Returns {orders, ga4, meta}."""
    rnd = random.Random(20261130)
    visitors = [(f"{r}/{c}", share) for r, cs in MIX.items() for c, share in cs.items()]
    orders, ga4, meta, number = [], [], [], 10600
    for d, n in enumerate(PER_DAY):
        for at in sorted(day0 + 86400 * (d + rnd.random()) for _ in range(n)):
            number += 1
            pick, x = visitors[0][0], rnd.random()
            for v, share in visitors:
                pick, x = v, x - share
                if x < 0:
                    break
            value = sum(p for p, chance in BASKET if rnd.random() < chance) or 4990
            late, lost, refunded = rnd.random() < .015, rnd.random() < .01, rnd.random() < .03
            region, choice = pick.split("/")
            pushed = value + SHIPPING
            order = {"id": f"FH-{number}", "at": round(at), "day": d, "value": pushed - (round(pushed * .1) if late else 0), "region": region, "choice": choice,
                     "consent": ANSWERS[choice], "gpc": choice == "gpc", "refunded": refunded, "client_id": f"{rnd.randrange(10**8, 10**9)}.{round(at)}", "version": live(at)}
            orders.append(order)
            g, pixel, server = sent(order["version"], pick)
            name = lambda i: i.replace(REFERENCE, order["id"])  # noqa: B023,E731
            if not lost:  # the shopper closed the payment page and never saw the thank-you page
                ga4 += [{"id": name(i), "value": pushed, "day": d} for i in g]
            ids = dict.fromkeys([name(i) for i in (() if lost else pixel)] + [name(i) for i in server])
            meta += [{"id": i, "value": pushed, "day": d} for i in ids]
    return {"orders": orders, "ga4": ga4, "meta": meta}
