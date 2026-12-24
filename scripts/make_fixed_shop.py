"""Build the generated parts of the demo shops. Run: python scripts/make_fixed_shop.py

- engine.js and gtm.js in both shops: the replay engine and the container each shop runs (version 40
  before the fixes, 41 after);
- shop-fixed/: the shop after a developer worked through the fix list. Eight of the ten planted bugs
  are fixed; two (BUG 2 and BUG 5) are left on purpose so there is still something open."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trackaudit import containers, gtm  # noqa: E402

SRC, DST = ROOT / "shop", ROOT / "shop-fixed"

FIXES = {
    "index.html": [("// BUG 1: the Google tag in gtm.js doesn't wait for consent, so it sends page_view right here", "// fixed in GTM: the Google tag waits for consent")],
    "product.html": [('value: "49.90"', "value: 49.90"), ('ecommerce("addToCart"', 'ecommerce("add_to_cart"'),
                     ('fbq("track", "AddToCart", { content_ids: ["SKU-APR-01"], value: 49.90, currency: "EUR" });',
                      'fbq("track", "AddToCart", { content_ids: ["SKU-APR-01"], value: 49.90, currency: "EUR" }, { eventID: "atc-7f3e2a" });')],
    "checkout.html": [(' user_email: "jane.doe@example.com",', ""),
                      ("function () { /* tag missing */ };",
                       'function () { ecommerce("add_payment_info", { currency: "EUR", value: 49.90, payment_type: "card", items: [{ item_id: "SKU-APR-01", item_name: "Linen apron", price: 49.90, quantity: 1 }] }); };')],
    "thanks.html": [("// BUG 8: gtm.js still has the old thank-you page tag, so this one push leaves as two purchase hits", "// fixed in GTM: the old thank-you page tag is paused"),
                    ('{ eventID: "FH-10482" }', '{ eventID: "order_FH-10482" }')],
}


def scripts(folder, container):
    shutil.copy(ROOT / "trackaudit" / "web" / "engine.js", folder / "engine.js")
    (folder / "gtm.js").write_text("window.__container = " + json.dumps(container, ensure_ascii=False) + ";\n", encoding="utf-8")


def main():
    history = containers.versions(gtm.load())
    scripts(SRC, history[40])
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
    scripts(DST, history[41])


if __name__ == "__main__":
    main()
