"""Build shop-fixed/: the demo shop after a developer worked through the fix list.
Eight of the ten planted bugs are fixed; two (BUG 2 and BUG 5) are left on purpose so the
before/after view shows what is still open. Run: python scripts/make_fixed_shop.py"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC, DST = ROOT / "shop", ROOT / "shop-fixed"

FIXES = {
    "index.html": [("window.__sendEarly = true;\ngtag(\"event\", \"page_view\", { page_title: \"Shop\" });\nwindow.__sendEarly = false;",
                    "gtag(\"event\", \"page_view\", { page_title: \"Shop\" });  // fixed: waits for consent")],
    "product.html": [('value: "49.90"', "value: 49.90"), ('ecommerce("addToCart"', 'ecommerce("add_to_cart"'),
                     ('fbq("track", "AddToCart", { content_ids: ["SKU-APR-01"], value: 49.90, currency: "EUR" });',
                      'fbq("track", "AddToCart", { content_ids: ["SKU-APR-01"], value: 49.90, currency: "EUR" }, { eventID: "atc-7f3e2a" });')],
    "checkout.html": [(' user_email: "jane.doe@example.com",', ""),
                      ("function () { /* tag missing */ };",
                       'function () { ecommerce("add_payment_info", { currency: "EUR", value: 49.90, payment_type: "card", items: [{ item_id: "SKU-APR-01", item_name: "Linen apron", price: 49.90, quantity: 1 }] }); };')],
    "thanks.html": [('window.addEventListener("load", sendPurchase);', "// fixed: the second purchase listener is removed"),
                    ('{ eventID: "FH-10482" }', '{ eventID: "order_FH-10482" }')],
}


def main():
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST)
    for page, subs in FIXES.items():
        p = DST / page
        text = p.read_text()
        for old, new in subs:
            assert old in text, (page, old)
            text = text.replace(old, new)
        p.write_text(text.replace("Synthetic demo shop with deliberate tracking bugs.", "Synthetic demo shop, after the fixes."))


if __name__ == "__main__":
    main()
