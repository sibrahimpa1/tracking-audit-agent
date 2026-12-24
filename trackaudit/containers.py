"""Container drafts: small edits on a GTM export, the published versions of the demo container and
a readable difference between two versions. web/engine.js has the same edits for the container view."""
from __future__ import annotations

import copy
import json

from .simulate import BUILT_IN, CONSENT_DEFAULT, GA4_EVENT, HTML, param, table, trigger_event

ALL_PAGES = "2147479553"
EVENT = r"^[A-Za-z][A-Za-z0-9_.]{0,39}$"


class BadEdit(ValueError):
    pass


def _t(value, key, type_="TEMPLATE"):
    return {"type": type_, "key": key, "value": value}


def _find(items: list, key: str, id_: str) -> dict:
    x = next((i for i in items if i[key] == id_), None)
    if x is None:
        raise BadEdit(f"the container has no {key[:-2]} {id_!r}")
    return x


def _next(items: list, key: str) -> str:
    return str(max([int(i[key]) for i in items if str(i[key]).isdigit()] + [0]) + 1)


def _trigger_for(cv: dict, event: str) -> str:
    """The trigger that waits for an event, created when there is none."""
    t = next((t for t in cv["trigger"] if trigger_event(t) == event), None)
    if t is None:
        t = {"triggerId": _next(cv["trigger"], "triggerId"), "name": f"CE - {event}", "type": "CUSTOM_EVENT",
             "customEventFilter": [{"type": "EQUALS", "parameter": [_t("{{_event}}", "arg0"), _t(event, "arg1")]}]}
        cv["trigger"].append(t)
    return t["triggerId"]


def _defaults_tag(cv: dict) -> dict:
    t = next((t for t in cv["tag"] if t["type"] == CONSENT_DEFAULT), None)
    if t is None:
        t = {"tagId": _next(cv["tag"], "tagId"), "name": "Consent defaults", "type": CONSENT_DEFAULT,
             "parameter": [{"type": "LIST", "key": "defaults", "list": []}, _t("false", "honourGpc")], "firingTriggerId": ["2147479572"]}
        cv["tag"].append(t)
    return t


def apply(container: dict, edits: list) -> dict:
    """A new container with the edits made, in order. An edit that doesn't fit raises BadEdit."""
    import re
    out = copy.deepcopy(container)
    cv = out["containerVersion"]
    for k in ("tag", "trigger", "variable"):
        cv.setdefault(k, [])
    for e in edits:
        do = e.get("do")
        if do in ("pause", "resume"):
            t = _find(cv["tag"], "tagId", e.get("tag"))
            t.pop("paused", None)
            if do == "pause":
                t["paused"] = True
        elif do == "listen":
            t = _find(cv["trigger"], "triggerId", e.get("trigger"))
            if t.get("type") != "CUSTOM_EVENT" or not re.match(EVENT, str(e.get("event"))):
                raise BadEdit("only a custom-event trigger can listen for an event name")
            t["customEventFilter"] = [{"type": "EQUALS", "parameter": [_t("{{_event}}", "arg0"), _t(e["event"], "arg1")]}]
        elif do == "wait":
            t = _find(cv["tag"], "tagId", e.get("tag"))
            t["consentSettings"] = {"consentStatus": "NEEDED", "consentType": {"type": "LIST", "list": [
                {"type": "TEMPLATE", "value": "ad_storage" if t["type"] == HTML else "analytics_storage"}]}}
            if ALL_PAGES in t.get("firingTriggerId", []):  # it may have to fire later, when the visitor accepts
                again = _trigger_for(cv, "consent_update")
                if again not in t["firingTriggerId"]:
                    t["firingTriggerId"].append(again)
                t["tagFiringOption"] = "ONCE_PER_LOAD"
        elif do == "unmap":
            t = _find(cv["tag"], "tagId", e.get("tag"))
            p = next((p for p in t.get("parameter", []) if p.get("key") == "eventSettingsTable"), None)
            keep = [r for r in (p or {}).get("list", []) if {x["key"]: x.get("value") for x in r["map"]}.get("parameter") != e.get("param")]
            if p is None or len(keep) == len(p["list"]):
                raise BadEdit(f"{t['name']} doesn't send {e.get('param')!r}")
            p["list"] = keep
        elif do == "send":
            if not re.match(EVENT, str(e.get("event"))):
                raise BadEdit("that is not an event name")
            cv["tag"].append({"tagId": _next(cv["tag"], "tagId"), "name": f"GA4 - {e['event']}", "type": GA4_EVENT,
                              "parameter": [_t(e["event"], "eventName"), _t("true", "sendEcommerceData", "BOOLEAN")],
                              "firingTriggerId": [_trigger_for(cv, e["event"])], "consentSettings": {"consentStatus": "NOT_SET"}})
        elif do == "default":
            if any(e.get(k) not in ("granted", "denied") for k in ("analytics_storage", "ad_storage")) or not isinstance(e.get("region"), str):
                raise BadEdit("a consent default is granted or denied, for a region")
            rows = next(p for p in _defaults_tag(cv)["parameter"] if p["key"] == "defaults")["list"]
            row = {"type": "MAP", "map": [_t(e["region"], "region"), _t(e["analytics_storage"], "analytics_storage"), _t(e["ad_storage"], "ad_storage")]}
            at = next((i for i, r in enumerate(rows) if r["map"][0]["value"] == e["region"]), None)
            if at is None:
                rows.append(row)
            else:
                rows[at] = row
        elif do == "gpc":
            next(p for p in _defaults_tag(cv)["parameter"] if p["key"] == "honourGpc")["value"] = "true" if e.get("on") else "false"
        elif do == "tidy":
            used = {i for t in cv["tag"] for i in t.get("firingTriggerId", [])}
            cv["trigger"] = [t for t in cv["trigger"] if t["triggerId"] in used]
            text = json.dumps(cv["tag"], ensure_ascii=False)
            cv["variable"] = [v for v in cv["variable"] if "{{" + v["name"] + "}}" in text]
        else:
            raise BadEdit(f"unknown edit {do!r}")
    return out


def diff(a: dict, b: dict) -> list:
    """What changed between two versions, one line each."""
    A, B, out = a["containerVersion"], b["containerVersion"], []
    names = {**{t["triggerId"]: t["name"] for t in A.get("trigger", []) + B.get("trigger", [])}, **{k: {ALL_PAGES: "All Pages"}.get(k, v) for k, v in BUILT_IN.items()}}

    def about(t):
        rows = [f"{r.get('parameter')} = {r.get('parameterValue')}" for r in table(t, "eventSettingsTable")]
        rows += [f"{r.get('region')}: analytics {r.get('analytics_storage')}, ads {r.get('ad_storage')}" for r in table(t, "defaults")]
        return {"paused": "yes" if t.get("paused") else "no", "fires on": ", ".join(names.get(i, i) for i in t.get("firingTriggerId", [])),
                "consent": t.get("consentSettings", {}).get("consentStatus", "NOT_SET"), "event": param(t, "eventName") or "", "sends": "; ".join(rows),
                "Global Privacy Control": param(t, "honourGpc") or "", "html": param(t, "html") or ""}
    for kind, key, view in (("tag", "tagId", about), ("trigger", "triggerId", lambda t: {"listens for": trigger_event(t) or t.get("type")}),
                            ("variable", "variableId", lambda v: {"reads": param(v, "name") or ""})):
        old, new = ({x[key]: x for x in V.get(kind, [])} for V in (A, B))
        for i, x in new.items():
            if i not in old:
                out.append({"kind": kind, "name": x["name"], "change": "added", "field": "", "from": "", "to": ""})
                continue
            was, now = view(old[i]), view(x)
            out += [{"kind": kind, "name": x["name"], "change": "changed", "field": f, "from": was[f], "to": now[f]} for f in now if was[f] != now[f]]
        out += [{"kind": kind, "name": x["name"], "change": "removed", "field": "", "from": "", "to": ""} for i, x in old.items() if i not in new]
    return out


def describe(d: dict) -> str:
    if d["change"] != "changed":
        return f"{d['kind']} {d['change']}: {d['name']}"
    if d["field"] == "paused":
        return f"{d['kind']} {'paused' if d['to'] == 'yes' else 'resumed'}: {d['name']}"
    return f"{d['name']}, {d['field']}: {d['from'] or 'nothing'} → {d['to'] or 'nothing'}"


FIXES = [{"do": "wait", "tag": "1"}, {"do": "wait", "tag": "9"}, {"do": "unmap", "tag": "6", "param": "user_email"}, {"do": "pause", "tag": "8"},
         {"do": "send", "event": "add_payment_info"}, {"do": "tidy"}]


def versions(first: dict) -> dict:
    """The demo container's history: 41 is the fix list, 42 is the agency's banner release with a
    second purchase tag in it, 43 rolls back to 41."""
    v41 = apply(first, FIXES)
    v42 = copy.deepcopy(v41)
    cv = v42["containerVersion"]
    cv["variable"].append({"variableId": "40", "name": "DLV - transaction_id", "type": "v", "parameter": [_t("transaction_id", "name")]}) if not any(
        v["name"] == "DLV - transaction_id" for v in cv["variable"]) else None
    cv["tag"] += [
        {"tagId": "20", "name": "GA4 - purchase (agency copy)", "type": GA4_EVENT, "parameter": [
            _t("purchase", "eventName"), _t("true", "sendEcommerceData", "BOOLEAN"), {"type": "LIST", "key": "eventSettingsTable", "list": [
                {"type": "MAP", "map": [_t("transaction_id", "parameter"), _t("{{DLV - transaction_id}}-lp", "parameterValue")]}]}],
         "firingTriggerId": [_trigger_for(cv, "purchase")], "consentSettings": {"consentStatus": "NOT_SET"}},
        {"tagId": "21", "name": "Banner impressions", "type": HTML, "parameter": [_t("<script>/* banner (synthetic) */</script>", "html")],
         "firingTriggerId": [ALL_PAGES], "consentSettings": {"consentStatus": "NOT_SET"}}]
    return {40: first, 41: v41, 42: v42, 43: copy.deepcopy(v41)}
