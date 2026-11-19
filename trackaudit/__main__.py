"""python -m trackaudit demo           audit the recorded captures, print the fix list, build site/
python -m trackaudit live [--base URL] capture the demo shop with headless Chrome first, then audit"""
from __future__ import annotations

import argparse
import json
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="trackaudit")
    ap.add_argument("cmd", choices=["demo", "live"])
    ap.add_argument("--base")
    ap.add_argument("--out", default="out")
    ap.add_argument("--site", default="site")
    ap.add_argument("--claude", action="store_true", help="explain with Claude (needs ANTHROPIC_API_KEY)")
    args = ap.parse_args(argv)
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
    if args.site:  # pass --site "" to skip
        from .site import build as build_site
        site = Path(args.site)
        build_site(rep, site / "index.html")
        shutil.copytree(ROOT / "shop", site / "shop", dirs_exist_ok=True)
        shutil.copytree(ROOT / "shop-fixed", site / "shop-fixed", dirs_exist_ok=True)
        print("site:", site / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
