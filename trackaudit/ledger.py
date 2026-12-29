"""Order-level reconciliation: every shop order against the purchases GA4 and Meta counted.

`reconcile` joins the three exports and gives each cent of difference one cause, so
orders + causes = what the tool reports, exactly. Money is in integer cents throughout.
`refund_events` turns the duplicates into GA4 refund events that take the extra revenue out again.
"""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, InvalidOperation

from .consent import NEEDS, POLICY, allowed

GA4_CAUSES = {
    "refund": "Refunds never sent to GA4",
    "duplicate": "Purchase sent twice",
    "value": "Different value",
    "leak": "Counted without analytics consent",
    "consent": "No analytics consent",
    "held": "Held back where the region allows it",
    "missing": "Never reached the thank-you page",
    "unknown": "No matching order",
}
META_CAUSES = {
    "refund": "Refunds, which Meta doesn't subtract",
    "duplicate": "Pixel and server event not matched",
    "value": "Different value",
    "leak": "Counted without ad consent",
    "consent": "No ad consent",
    "held": "Held back where the region allows it",
    "missing": "Never reached Meta",
    "unknown": "No matching order",
}
MAX_ROWS = 200_000


def cents(v) -> int:
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        raise ValueError(f"{str(v)[:30]!r} is not an amount")
    if not d.is_finite() or abs(d) > 10**9:
        raise ValueError(f"{str(v)[:30]!r} is not an amount")
    return int((d * 100).to_integral_value())


def _order_of(tx: str, orders: dict):
    """The order a transaction ID belongs to: the ID itself, or the ID with something added to it."""
    if tx in orders:
        return tx
    parts = re.split(r"[^A-Za-z0-9]+", tx)
    for size in range(len(parts), 0, -1):
        for i in range(len(parts) - size + 1):
            m = re.search(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]+".join(map(re.escape, parts[i:i + size])) + r"(?![A-Za-z0-9])", tx) if parts[i] else None
            if m and m.group() in orders:
                return m.group()
    return None


def reconcile(orders: list, rows: list, vendor: str = "ga4", policy: dict | None = None) -> dict:
    """orders: {id, value, region, consent: {analytics_storage?, ad_storage?}, gpc, refunded}
    rows: {id, value} as the tool counted them. value is in cents.
    Returns per-order effects and the bridge from net orders to the reported total."""
    policy = policy or POLICY
    by_id = {}
    for o in orders:
        if o["id"] in by_id:
            raise ValueError(f"order {o['id']} is in the file twice")
        by_id[o["id"]] = o
    got: dict = {}
    unknown = []
    for r in rows:
        k = _order_of(str(r["id"]), by_id)
        (got.setdefault(k, []) if k else unknown).append(r)
    out = []
    for o in orders:
        mine, effects = got.get(o["id"], []), {}
        first = next((r for r in mine if str(r["id"]) == o["id"]), mine[0] if mine else None)
        may = allowed(policy.get(o["region"], "opt-in"), vendor, o["consent"], o.get("gpc", False))
        if first is None:
            # a refunded order that was never counted is worth nothing on either side
            why = "consent" if not may else "held" if o["consent"].get(NEEDS[vendor]) is None else "missing"
            if not o["refunded"]:
                effects[why] = -o["value"]
        else:
            if not may:
                effects["leak"] = first["value"]
                if not o["refunded"]:
                    effects["consent"] = -o["value"]
            else:
                if first["value"] != o["value"]:
                    effects["value"] = first["value"] - o["value"]
                if o["refunded"]:
                    effects["refund"] = o["value"]
            extra = sum(r["value"] for r in mine) - first["value"]
            if len(mine) > 1:
                effects["duplicate"] = extra
        out.append({"id": o["id"], "count": len(mine), "effects": effects, "extra": [str(r["id"]) for r in mine if r is not first],
                    "extra_cents": [r["value"] for r in mine if r is not first]})
    net = sum(0 if o["refunded"] else o["value"] for o in orders)
    names = GA4_CAUSES if vendor == "ga4" else META_CAUSES
    causes = {k: {"cents": 0, "orders": 0} for k in names}
    for x in out:
        for k, v in x["effects"].items():
            causes[k]["cents"] += v
            causes[k]["orders"] += 1
    causes["unknown"] = {"cents": sum(r["value"] for r in unknown), "orders": len(unknown)}
    reported = sum(r["value"] for r in rows)
    assert net + sum(c["cents"] for c in causes.values()) == reported, "the bridge must add up"
    return {"net": net, "reported": reported, "causes": {k: dict(v, label=names[k]) for k, v in causes.items() if v["orders"]},
            "orders": out, "unknown": [str(r["id"]) for r in unknown]}


def refund_events(orders: list, result: dict, currency: str = "EUR") -> list:
    """GA4 Measurement Protocol bodies that refund each duplicate under the ID and for the amount it was counted with.
    A duplicate that reused the order's own ID is left out: a refund would hit the real purchase too."""
    by_id, out = {o["id"]: o for o in orders}, []
    for x in result["orders"]:
        for tx, counted in zip(x["extra"], x.get("extra_cents") or [by_id[x["id"]]["value"]] * len(x["extra"])):
            if tx != x["id"] and by_id[x["id"]].get("client_id"):
                out.append({"client_id": by_id[x["id"]]["client_id"], "events": [
                    {"name": "refund", "params": {"transaction_id": tx, "currency": currency, "value": counted / 100}}]})
    return out


def csv_safe(v) -> str:
    """Spreadsheets run a cell that starts like a formula. IDs come from outside, so quote them."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "@", "\t", "\r") or (s[:1] == "-" and not re.fullmatch(r"-\d+(\.\d+)?", s)) else s


def orders_csv(orders: list, ga4: dict, meta: dict | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["order", "value", "refunded", "region", "ga4_purchases", "ga4_difference", "ga4_causes", "meta_purchases", "meta_difference", "meta_causes"])
    m = {x["id"]: x for x in (meta or {"orders": []})["orders"]}
    for o, g in zip(orders, ga4["orders"]):
        cells = [o["id"], f"{o['value'] / 100:.2f}", "yes" if o["refunded"] else "no", o["region"]]
        for x in (g, m.get(o["id"])):
            cells += [x["count"], f"{sum(x['effects'].values()) / 100:.2f}", " + ".join(x["effects"])] if x else ["", "", ""]
        w.writerow([csv_safe(c) for c in cells])
    return buf.getvalue()


def to_csv(rows: list) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows([csv_safe(c) for c in row] for row in rows)
    return buf.getvalue()


def read_orders(text: str) -> list:
    """CSV with id, value and, when you have them, region, analytics, ads (granted/denied/empty), gpc, refunded, client_id."""
    out = []
    for r in _rows(text, ("id", "value")):
        consent = {k: r[c].lower() for k, c in (("analytics_storage", "analytics"), ("ad_storage", "ads")) if r.get(c, "").lower() in ("granted", "denied")}
        out.append({"id": r["id"], "value": cents(r["value"]), "region": r.get("region") or "EEA", "consent": consent, "gpc": _yes(r.get("gpc")),
                    "refunded": _yes(r.get("refunded")), "client_id": r.get("client_id", "")})
    return out


def read_purchases(text: str) -> list:
    return [{"id": r["id"], "value": cents(r["value"])} for r in _rows(text, ("id", "value"))]


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "yes", "true")


def _rows(text: str, need: tuple) -> list:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    head = [str(h).strip().lower() for h in reader.fieldnames or []]
    if any(n not in head for n in need):
        raise ValueError(f"the file needs the columns {', '.join(need)}")
    reader.fieldnames = head
    out = []
    for i, r in enumerate(reader):
        if i >= MAX_ROWS:
            raise ValueError(f"more than {MAX_ROWS} rows")
        out.append({k: (v or "").strip() for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)})
    return out
