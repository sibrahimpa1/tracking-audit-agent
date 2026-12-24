"""Write samples/fernhill.har: a made-up visit to a made-up shop, in the format Chrome exports.
The visitor allows analytics but not advertising. Run: python scripts/make_sample_har.py"""
import json
from pathlib import Path
from urllib.parse import quote, urlencode

OUT = Path(__file__).resolve().parent.parent / "samples" / "fernhill.har"
SHOP = "https://fernhill.example"
APRON, MUG = "idFG-101~nmLinen apron~pr49.9~qt1", "idFG-204~nmStoneware mug~pr18~qt1"


def entry(ms, url, body=None):
    request = {"method": "POST" if body else "GET", "url": url, "headers": [], "cookies": []}
    if body:
        request["postData"] = {"mimeType": "text/plain", "text": body}
    return {"startedDateTime": f"2026-12-10T10:{ms // 60000:02d}:{ms % 60000 // 1000:02d}.{ms % 1000:03d}Z", "time": 40, "request": request, "response": {"status": 204, "headers": [], "content": {"size": 0}}}


def ga4(ms, page, title, *events):
    shared = {"v": "2", "tid": "G-DEMO000000", "gcs": "G101", "cid": "1804.1702", "dl": SHOP + page, "dt": title}
    lines = [urlencode(e, quote_via=quote) for e in events]
    return entry(ms, "https://region1.google-analytics.com/g/collect?" + urlencode({**shared, **(events[0] if len(lines) == 1 else {})}, quote_via=quote), None if len(lines) == 1 else "\r\n".join(lines))


def meta(ms, page, event, eid=None, **data):
    q = {"id": "100000000000000", "ev": event, "dl": SHOP + page, **{f"cd[{k}]": v for k, v in data.items()}, **({"eid": eid} if eid else {})}
    return entry(ms, "https://www.facebook.com/tr/?" + urlencode(q, quote_via=quote))


HOME, APRON_PAGE, CART, CHECKOUT, THANKS = "/", "/products/linen-apron", "/cart", "/checkout?email=jane.doe%40example.com", "/thank-you?order=FH-20977"
MONEY = {"cu": "EUR"}
ENTRIES = [
    entry(0, SHOP + HOME),
    ga4(640, HOME, "Fernhill Goods", {"en": "page_view"}), ga4(655, HOME, "Fernhill Goods", {"en": "page_view"}), meta(810, HOME, "PageView"),
    ga4(1220, HOME, "Fernhill Goods", {"en": "view_item_list", "ep.item_list_name": "Home", "pr1": APRON, "pr2": MUG}),
    entry(9000, SHOP + APRON_PAGE),
    ga4(9410, APRON_PAGE, "Linen apron", {"en": "page_view"}), meta(9600, APRON_PAGE, "ViewContent", "vc.20977.1", content_ids='["FG-101"]', value="49.90", currency="EUR"),
    ga4(9700, APRON_PAGE, "Linen apron", {"en": "view_item", **MONEY, "epn.value": "49.9", "pr1": APRON}),
    ga4(21300, APRON_PAGE, "Linen apron", {"en": "add_to_cart", **MONEY, "ep.value": "EUR 49.90", "pr1": APRON}), meta(21340, APRON_PAGE, "AddToCart", "atc.20977.1", value="49.90", currency="EUR"),
    entry(26000, SHOP + CART),
    ga4(26500, CART, "Your cart", {"en": "page_view"}, {"en": "view_cart", **MONEY, "epn.value": "49.9", "pr1": APRON}),
    ga4(33800, CART, "Your cart", {"en": "begin_checkout", "epn.value": "49.9", "pr1": APRON}),
    entry(35000, SHOP + CHECKOUT),
    ga4(35450, CHECKOUT, "Checkout", {"en": "page_view"}), ga4(61200, CHECKOUT, "Checkout", {"en": "add_shipping_info", **MONEY, "epn.value": "49.9", "ep.shipping_tier": "Standard", "pr1": APRON}),
    ga4(88400, CHECKOUT, "Checkout", {"en": "add_payment_info", **MONEY, "epn.value": "49.9", "pr1": APRON}),
    entry(94000, SHOP + THANKS),
    ga4(94510, THANKS, "Thank you", {"en": "page_view"}), meta(94700, THANKS, "Purchase", None, value="49.90", currency="EUR"),
    ga4(94820, THANKS, "Thank you", {"en": "purchase", **MONEY, "epn.value": "54.8", "epn.shipping": "4.9", "ep.transaction_id": "FH-20977", "pr1": APRON}),
]

if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"log": {"version": "1.2", "creator": {"name": "make_sample_har.py", "version": "1"}, "pages": [], "entries": ENTRIES}}, indent=1) + "\n", encoding="utf-8")
