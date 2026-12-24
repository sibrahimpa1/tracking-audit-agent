"""Plain-language explanations of findings, written by a model and checked by code.

The model gets the finding and its evidence and writes 2-3 sentences for a marketing manager.
Code accepts the text only if it names the event the finding is about, mentions no event that
is neither in the plan nor in the capture, uses no number that isn't in the finding, and stays
under 90 words. Otherwise the rule's own
explanation is shown. Offline, recorded explanations are replayed.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPLAY = ROOT / "recordings" / "explanations.json"
MAX_WORDS = 90
EVENTISH = re.compile(r"\b([a-z]+(?:_[a-z]+)+|[a-z]+[A-Z][A-Za-z]+)\b")

SYSTEM = """Explain a tracking-audit finding to a marketing manager in 2-3 plain sentences:
what is wrong, what it does to their reports, and what to ask the developer for. Use the exact
event and parameter names from the finding. Do not mention any other events."""


class ReplayExplainer:
    name = "replay"

    def __init__(self, path: Path = REPLAY):
        self.records = json.loads(path.read_text()) if path.exists() else {}

    def explain(self, finding: dict) -> str:
        return self.records.get(f"{finding['rule']}:{finding['event']}", "")


class ClaudeExplainer:
    def __init__(self, model: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("LLM_MODEL", "claude-opus-5-5")
        self.name = f"anthropic:{self.model}"

    def explain(self, finding: dict) -> str:
        r = self.client.beta.messages.create(
            model=self.model, max_tokens=16000, system=SYSTEM, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": json.dumps(finding)}])
        if r.stop_reason == "refusal":
            return ""
        return "".join(b.text for b in r.content if b.type == "text").strip()


NUMBER = re.compile(r"\d[\d.,]*")


def _amount(num: str) -> str:
    """The number without the punctuation around it, so 49.90 and 49.9 are the same."""
    num = num.rstrip("%.,")
    return num.rstrip("0").rstrip(".") if "." in num else num


def check(text: str, finding: dict, known_events: set) -> list:
    problems = []
    if not text:
        return ["no explanation"]
    if finding["event"] not in text:
        problems.append(f"does not name the event '{finding['event']}'")
    for tok in set(EVENTISH.findall(text)):
        looks_like_event = tok not in known_events and (tok.endswith(("_view", "_info", "_cart", "_item", "_list")) or tok in {"add_to_basket", "checkout_complete", "order_complete"})
        if looks_like_event:
            problems.append(f"mentions '{tok}', which is neither planned nor captured")
    source = {_amount(n) for n in NUMBER.findall(json.dumps(finding, ensure_ascii=False))}
    for num in re.findall(r"\b\d[\d.,]*%?", text):
        if _amount(num) not in source:
            problems.append(f"number '{num}' is not in the finding or its evidence")
    if len(text.split()) > MAX_WORDS:
        problems.append(f"{len(text.split())} words, limit {MAX_WORDS}")
    return problems


def explain_all(report: dict, capture: dict, plan: dict, explainer=None) -> None:
    explainer = explainer or ReplayExplainer()
    known = set(plan["events"]) | {p.get("event") for s in capture["steps"] for p in s["dataLayer"] if p.get("event")}
    for f in report["findings"]:
        text = explainer.explain(f)
        problems = check(text, f, known)
        f["explanation"] = text if not problems else f["detail"]
        f["explanation_source"] = explainer.name if not problems else "rule text (model text rejected)" if text else "rule text"
        f["explanation_problems"] = problems if text else []
