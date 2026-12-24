"""Walk the funnel in a real headless browser and capture every dataLayer push and GA4 hit.

Each step is loaded with ?audit=1, which runs the page's scripted user actions (accept the
cookie banner, add to cart, check out...) and then writes what the page pushed and sent into
<pre id="__audit">. Chrome's --dump-dom returns the final DOM, so no browser driver is needed.
"""
from __future__ import annotations

import glob
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNNEL = [("home", "index.html"), ("product", "product.html"), ("cart", "cart.html"),
          ("checkout", "checkout.html"), ("purchase", "thanks.html")]


class ChromeMissing(RuntimeError):
    """No browser to capture with. An ordinary error, so a job fails and the worker lives."""


def find_chrome() -> str:
    candidates = [os.environ.get("CHROME", ""), shutil.which("google-chrome") or "", shutil.which("chromium") or "",
                  shutil.which("chromium-browser") or ""]
    candidates += sorted(glob.glob(os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell")))
    for c in candidates:
        if c and os.path.exists(c):
            return c
    raise ChromeMissing("No Chrome found. Set CHROME=/path/to/chrome, or use the recorded captures (offline demo).")


def capture_page(chrome: str, url: str, timeout: int = 60) -> dict:
    profile = tempfile.mkdtemp(prefix="ta-")
    try:
        flags = ["--headless=new" if "headless-shell" not in chrome else "--headless", "--disable-gpu", f"--user-data-dir={profile}",
                 "--virtual-time-budget=3000"]
        if url.startswith("file:"):
            flags.append("--allow-file-access-from-files")
        if os.environ.get("CHROME_NO_SANDBOX") == "1":  # containers without user namespaces
            flags.append("--no-sandbox")
        out = subprocess.run([chrome, *flags, "--dump-dom", url], capture_output=True, text=True, timeout=timeout).stdout
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    m = re.search(r'<pre id="__audit">(.*?)</pre>', out, re.S)
    if not m:
        raise RuntimeError(f"no audit block in {url}")
    return json.loads(html.unescape(m.group(1)))


def capture(base: str | None = None, shop: str = "shop", region: str = "EEA", choice: str = "accept") -> dict:
    """Capture all funnel steps for one kind of visitor. base defaults to the local shop folder as file:// URLs."""
    chrome = find_chrome()
    base = base or (ROOT / shop).as_uri() + "/"
    steps = []
    for step, page in FUNNEL:
        data = capture_page(chrome, f"{base}{page}?audit=1&region={region}&choice={choice}")
        steps.append({"step": step, "page": page, "title": data.get("title", ""), "dataLayer": data["dataLayer"], "times": data.get("times", []),
                      "calls": data.get("calls", []), "hits": data["hits"], "pixel": data.get("pixel", []), "end": data.get("end", 0)})
    return {"site": "Fernhill Goods (synthetic demo shop)", "region": region, "choice": choice, "gpc": choice == "gpc", "steps": steps}


def capture_all(shops=("shop", "shop-fixed")) -> dict:
    """Every kind of visitor in both shops: {shop: {"EEA/accept": capture}}."""
    from concurrent.futures import ThreadPoolExecutor

    from .consent import scenarios
    jobs = [(shop, r, c) for shop in shops for r, c in scenarios()]
    with ThreadPoolExecutor(3) as pool:
        done = list(pool.map(lambda j: capture(None, *j), jobs))
    out = {shop: {} for shop in shops}
    for (shop, r, c), cap in zip(jobs, done):
        out[shop][f"{r}/{c}"] = cap
    return out


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="trackaudit.walker")
    ap.add_argument("--base", help="shop base URL, e.g. https://sibrahimpa1.github.io/tracking-audit-agent/shop/")
    ap.add_argument("--shop", default="shop", help="shop (with the bugs) or shop-fixed (after the fixes)")
    ap.add_argument("--out")
    ap.add_argument("--all-visitors", action="store_true", help="record both shops for every region and consent choice (recordings/)")
    args = ap.parse_args()
    if args.all_visitors:
        every = capture_all()
        for shop, name in (("shop", "captures.json"), ("shop-fixed", "captures-fixed.json")):
            (ROOT / "recordings" / name).write_text(json.dumps(every[shop]["EEA/accept"], indent=1))
        (ROOT / "recordings" / "sessions.json").write_text(json.dumps(every, separators=(",", ":"), ensure_ascii=False))
        print(", ".join(f"{shop}: {len(s)} visitors" for shop, s in every.items()))
        return 0
    out = args.out or str(ROOT / "recordings" / ("captures.json" if args.shop == "shop" else "captures-fixed.json"))
    data = capture(args.base, args.shop)
    Path(out).write_text(json.dumps(data, indent=1))
    for s in data["steps"]:
        print(f"{s['step']:<9} pushes={len(s['dataLayer']):>2} hits={len(s['hits']):>2}  "
              + ", ".join(p.get("event", "-") for p in s["dataLayer"] if p.get("event")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
