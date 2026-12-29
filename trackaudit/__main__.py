"""python -m trackaudit demo           audit the recorded captures, print the fix list, build site/
python -m trackaudit live [--base URL] capture the demo shop with headless Chrome first, then audit
python -m trackaudit preview FILE      check a GTM container export before publishing it
python -m trackaudit har FILE          audit a recording of any site, exported from the browser's DevTools
python -m trackaudit plan FILE         draft a tracking plan from such a recording
python -m trackaudit reconcile --orders a.csv --ga4 b.csv
python -m trackaudit token USER        make an API token"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import shutil
from pathlib import Path

from .audit import ROOT
from .report import build, build_demo, load_capture


def show(rep: dict) -> None:
    print(f"tracking health {rep['health']}/100 · " + ", ".join(f"{v} {k}" for k, v in rep["counts"].items() if v))
    for f in rep["findings"]:
        print(f"  {f['id']} {f['severity']:<8} {f['step']:<9} {f['title']}")
    rejected = [f["id"] for f in rep["findings"] if f["explanation_problems"]]
    if rejected:
        print("  model explanations rejected by checks:", ", ".join(rejected))


def token(user, ap) -> int:
    from .service import USERS
    if user not in USERS:
        ap.error(f"token needs a user: {', '.join(USERS)}")
    t = secrets.token_urlsafe(32)
    print(f"token (shown once): {t}\nTALLY_TOKENS entry:  {user}:{hashlib.sha256(t.encode()).hexdigest()}")
    return 0


def preview_file(args, ap) -> int:
    """Exit code 1 when the change would break something, so a release script can stop on it."""
    from . import capi, containers, gtm
    from .audit import load_plan
    from .demo_orders import sessions
    from .preview import preview
    if not args.target:
        ap.error("preview needs a container export")
    read = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))  # noqa: E731
    draft, server = read(args.target), None
    current = read(args.current) if args.current else containers.versions(gtm.load())[43]
    if args.sessions:
        cap = read(args.sessions)
        runs = {f"{cap.get('region', 'EEA')}/{cap.get('choice', 'accept')}": {**cap, "region": cap.get("region", "EEA")}}
    else:
        runs, server = sessions()["shop-fixed"], capi.load_server()
    r = preview(current, draft, runs, load_plan(), server)
    for d in containers.diff(current, draft):
        print("  " + containers.describe(d))
    print(f"health {r['before']['health']} -> {r['after']['health']} · purchases per 100 orders {r['before']['purchases_per_100']} -> {r['after']['purchases_per_100']}")
    for name in ("fixed", "introduced"):
        for f in r[name]:
            print(f"  {name:<10} {f['severity']:<8} {f['title']}")
    for x in r["new_leaks"]:
        print(f"  {'leak':<10} {x['visitor']:<18} {x['vendor']} {x['event']} on {x['step']}")
    for x in r["not_simulated"]:
        print(f"  not simulated: {x}")
    new = [f for f in r["introduced"] if f["severity"] in ("critical", "high")] + r["new_leaks"]
    print("ok to publish" if r["safe"] else "do not publish" if new else "check by hand: the replay does not cover " + ", ".join(r["unchecked"]))
    return 0 if r["safe"] else 1


def har_file(args, ap) -> int:
    """Exit code 1 when the visit has a critical problem."""
    from .audit import load_plan
    from .har import audit_har
    if not args.target:
        ap.error("har needs a file")
    try:
        rep = audit_har(json.loads(Path(args.target).read_text(encoding="utf-8-sig")), load_plan(Path(args.plan)) if args.plan else None)
    except (OSError, ValueError) as e:
        ap.error(f"{args.target}: " + ("that is not a HAR file" if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)) else str(e)))
    print(f"{rep['site']}: {len(rep['steps'])} pages, tracking health {rep['health']}/100")
    for f in rep["findings"]:
        print(f"  {f['id']} {f['severity']:<8} {f['step']}  {f['title']}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "har-report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    return 1 if rep["counts"]["critical"] else 0


def plan_file(args, ap) -> int:
    """Prints the draft, or writes it to --plan. It says what the site sends, not what it should send."""
    from .audit import load_plan
    from .plans import from_recording
    if not args.target:
        ap.error("plan needs a recording")
    try:
        out = from_recording(json.loads(Path(args.target).read_text(encoding="utf-8-sig")), load_plan())
    except (OSError, ValueError) as e:
        ap.error(f"{args.target}: " + ("that is not a HAR file" if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)) else str(e)))
    text = json.dumps(out["plan"], indent=1, ensure_ascii=False) + "\n"
    if args.plan:
        Path(args.plan).write_text(text, encoding="utf-8")
        print(f"{args.plan}: {len(out['plan']['events'])} events from {out['site']}" + (f"; left out as personal data: {', '.join(out['left_out'])}" if out["left_out"] else ""))
    else:
        print(text, end="")
    return 0


def reconcile_files(args, ap) -> int:
    from . import ledger
    if not args.orders or not (args.ga4 or args.meta):
        ap.error("reconcile needs --orders and --ga4 or --meta")
    read = lambda p: Path(p).read_text(encoding="utf-8")  # noqa: E731
    orders, books = ledger.read_orders(read(args.orders)), {}
    for tool, path in (("ga4", args.ga4), ("meta", args.meta)):
        if not path:
            continue
        b = books[tool] = ledger.reconcile(orders, ledger.read_purchases(read(path)), tool)
        print(f"{tool}: orders after refunds {b['net'] / 100:,.2f}")
        for c in b["causes"].values():
            print(f"  {c['label']:<40} {c['orders']:>6} orders {c['cents'] / 100:>+14,.2f}")
        print(f"  {'reported':<40} {'':>13} {b['reported'] / 100:>14,.2f}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if "ga4" in books:
        (out / "orders.csv").write_text(ledger.orders_csv(orders, books["ga4"], books.get("meta")), encoding="utf-8")
        refunds = ledger.refund_events(orders, books["ga4"])
        (out / "refunds.ndjson").write_text("".join(json.dumps(x) + "\n" for x in refunds), encoding="utf-8")
        print(f"{out / 'orders.csv'}, {out / 'refunds.ndjson'} ({len(refunds)} refund events)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trackaudit")
    ap.add_argument("cmd", choices=["demo", "live", "token", "preview", "har", "plan", "reconcile"])
    ap.add_argument("target", nargs="?", help="token: who it is for. preview: the container export to check. har: the recording")
    ap.add_argument("--plan", help="har: your own tracking plan, with page addresses as steps. plan: where to write the draft")
    ap.add_argument("--current", help="preview: the export that is live now")
    ap.add_argument("--sessions", help="preview: a capture to replay instead of the demo shop")
    ap.add_argument("--orders", help="reconcile: CSV with id, value[, region, analytics, ads, gpc, refunded, client_id]")
    ap.add_argument("--ga4", help="reconcile: CSV with id (transaction ID), value")
    ap.add_argument("--meta", help="reconcile: CSV with id (event ID), value")
    ap.add_argument("--base")
    ap.add_argument("--out", default="out")
    ap.add_argument("--site", default="site")
    ap.add_argument("--claude", action="store_true", help="explain with Claude (needs ANTHROPIC_API_KEY)")
    args = ap.parse_args(argv)
    if args.cmd == "token":
        return token(args.target, ap)
    if args.cmd == "preview":
        return preview_file(args, ap)
    if args.cmd == "har":
        return har_file(args, ap)
    if args.cmd == "plan":
        return plan_file(args, ap)
    if args.cmd == "reconcile":
        return reconcile_files(args, ap)
    explainer = None
    if args.claude:
        from .explain import ClaudeExplainer
        explainer = ClaudeExplainer()
    if args.cmd == "live":
        from . import capi, gtm
        from .walker import capture
        rep = build(capture(args.base), explainer, fixed=capture(None, "shop-fixed") if not args.base else None,
                    container=gtm.load(), server_events=capi.load_server())
    else:
        rep = build_demo(explainer)
    show(rep)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1))
    if args.site and args.cmd == "demo":  # the site shows the recorded demo; pass --site "" to skip
        from .site import build as build_site
        site = Path(args.site)
        build_site(site / "index.html")
        shutil.copytree(ROOT / "shop", site / "shop", dirs_exist_ok=True)
        shutil.copytree(ROOT / "shop-fixed", site / "shop-fixed", dirs_exist_ok=True)
        print("site:", site / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
