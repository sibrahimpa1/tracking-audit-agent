"""Container changes under review, and the guard that watches what really goes live.

A change is proposed with its replay attached, approved by a second person, exported and published
in GTM by whoever holds that right; Tally asks only for read access. When a new version goes live
its content is compared with what was approved. A match closes the change. Anything else is replayed
at once and reported, so a release nobody reviewed is known in minutes, not after the next audit.
"""
from __future__ import annotations

import copy
import hashlib
import json

from . import containers
from .simulate import BUILT_IN

SKIP = {"fingerprint", "accountId", "containerId", "workspaceId", "path", "tagManagerUrl", "parentFolderId", "notes", "monitoringMetadata",
        "monitoringMetadataTagNameKey", "tagId", "triggerId", "variableId", "uniqueTriggerId"}
USUAL = {"paused": (False, None), "tagFiringOption": ("ONCE_PER_EVENT", None)}


def content_hash(container: dict) -> str:
    """The same for two containers that do the same: GTM renumbers what it imports, so tags name
    their triggers here, and order, notes and account fields don't count."""
    cv = container["containerVersion"]
    names = {**BUILT_IN, **{t["triggerId"]: t["name"] for t in cv.get("trigger", [])}}

    def tidy(x):
        if isinstance(x, dict):
            out = {k: tidy(v) for k, v in x.items() if k not in SKIP and not (k in USUAL and v in USUAL[k])}
            if out.get("consentSettings") in ({"consentStatus": "NOT_SET"}, {}):
                del out["consentSettings"]
            return out
        return [tidy(v) for v in x] if isinstance(x, list) else x
    parts = {}
    for kind in ("tag", "trigger", "variable"):
        rows = []
        for item in cv.get(kind, []):
            row = tidy(item)
            for k in ("firingTriggerId", "blockingTriggerId"):
                if row.get(k):
                    row[k] = sorted(names.get(i, i) for i in row[k])
            if isinstance(row.get("parameter"), list):
                row["parameter"] = sorted(row["parameter"], key=lambda p: str(p.get("key")))
            rows.append(row)
        parts[kind] = sorted(rows, key=lambda r: r.get("name", ""))
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def summary(p: dict) -> dict:
    brief = lambda fs: [{"severity": f["severity"], "title": f["title"]} for f in fs]  # noqa: E731
    leaks: dict = {}
    for x in p["new_leaks"]:
        leaks.setdefault((x["visitor"], x["vendor"]), []).append(x["event"])
    breaks = bool(p["new_leaks"]) or any(f["severity"] in ("critical", "high") for f in p["introduced"])
    return {"verdict": "safe" if p["safe"] else "breaks" if breaks else "check", "unchecked": p["unchecked"], "fixed": brief(p["fixed"]), "introduced": brief(p["introduced"]),
            "leaks": [{"visitor": v, "vendor": w, "events": e} for (v, w), e in leaks.items()],
            "health": [p["before"]["health"], p["after"]["health"]], "purchases": [p["before"]["purchases_per_100"], p["after"]["purchases_per_100"]]}


class Changes:
    """The part of the service that owns changes and releases."""

    def __init__(self, svc):
        self.svc, self.s, self.audit = svc, svc.s, svc.audit

    # ------------------------------------------------------------------ what is live
    def live(self):
        """{version, container} from GTM, or None when it isn't connected."""
        got = self.svc.adapters["GTM API"].call("live")
        return got and got.get("containerVersion") and {"version": str(got["containerVersion"].get("containerVersionId") or ""), "name": got["containerVersion"].get("name", ""), "container": got}

    def _live(self):
        live = self.live()
        if not live:
            raise ValueError("GTM isn't connected.")
        return live

    # ------------------------------------------------------------------ a change
    def propose(self, user, title, edits=None, container=None, note=""):
        who = self.svc._require(user, "change.propose")
        title, note = str(title or "").strip(), str(note or "").strip()
        if not 3 <= len(title) <= 120 or len(note) > 500:
            raise ValueError("a change needs a title of 3 to 120 characters")
        if bool(edits) == bool(container):
            raise ValueError("send either edits or a container")
        live = self._live()
        draft = self._apply(live["container"], edits) if edits else container
        body = self._weigh(live, draft)
        with self.s.tx():
            number = self.s.next_number("change", 1)
            cid = f"C-{number}"
            self.s.put("change", cid, {"id": cid, "title": title, "note": note, "by": user, "at": self.s.clock(), "edits": edits, "container": draft, **body,
                                       "history": [self._line(f"proposed by {who['name']}")]}, status="review")
            self.audit.record(user, "change.proposed", f"change:{cid}", {"title": title, "base": live["version"], "verdict": body["effect"]["verdict"]}, who["role"])
        self.svc.notify(f"{who['name']} proposed a container change: {title}", f"notify:change:{cid}")
        return self.get(cid)

    def _apply(self, container, edits):
        if not isinstance(edits, list) or len(edits) > 200:
            raise ValueError("at most 200 edits")
        try:
            return containers.apply(container, edits)
        except (AttributeError, TypeError, KeyError):
            raise ValueError("those are not container edits")

    def _weigh(self, live, draft):
        out = self.svc.replay(live["container"], draft)
        lines = [containers.describe(d) for d in containers.diff(live["container"], draft)]
        if not lines:
            raise ValueError("That is what is live already.")
        return {"base": live["version"], "base_hash": content_hash(live["container"]), "hash": content_hash(draft), "lines": lines[:200], "effect": summary(out)}

    def _line(self, what):
        return {"at": self.s.clock(), "what": what}

    def _open(self, cid, *states):
        c = self.s.get("change", cid)
        if c is None:
            raise KeyError(cid)
        if c["_status"] not in states:
            raise ValueError(f"the change is {c['_status']}")
        return c

    def _save(self, c, status, what, **more):
        data = {k: v for k, v in c.items() if not k.startswith("_")}
        data.update(more)
        data["history"] = c["history"] + [self._line(what)]
        self.s.put("change", c["id"], data, status=status, expect_version=c["_version"])

    def get(self, cid):
        c = self.s.get("change", cid)
        if c is None:
            raise KeyError(cid)
        return {k: v for k, v in c.items() if k != "container"}

    def approve(self, user, cid, note=""):
        who = self.svc._require(user, "change.approve")
        c = self._open(cid, "review")
        if c["by"] == user:
            raise ValueError("Someone else has to approve your change.")
        note = str(note or "").strip()[:500]
        live = self._live()
        if content_hash(live["container"]) != c["base_hash"]:
            raise ValueError(f"GTM {live['version']} went live since this was proposed. Replay the change first.")
        effect = summary(self.svc.replay(live["container"], c["container"]))  # the visits may be newer than the proposal
        if effect["verdict"] == "breaks":
            raise ValueError("The replay shows that this change breaks something.")
        if effect["verdict"] == "check" and not note:
            raise ValueError("The replay doesn't cover all of this change. Say how it was checked.")
        with self.s.tx():
            self._save(c, "approved", f"approved by {who['name']}" + (f": {note}" if note else ""), effect=effect, approved_by=user)
            self.audit.record(user, "change.approved", f"change:{cid}", {"hash": c["hash"][:12], "note": note}, who["role"])
        self.svc.notify(f"{who['name']} approved: {c['title']}. It can be published in GTM.", f"notify:approved:{cid}:{c['_version']}")
        return self.get(cid)

    def close(self, user, cid, reason=""):
        """The author withdraws a change; an approver sends it back with a reason."""
        c = self._open(cid, "review", "approved")
        reason = str(reason or "").strip()[:500]
        mine = c["by"] == user
        who = self.svc._require(user, "change.propose" if mine else "change.approve")
        if not mine and not reason:
            raise ValueError("Say why the change is sent back.")
        with self.s.tx():
            self._save(c, "withdrawn" if mine else "rejected", (f"withdrawn by {who['name']}" if mine else f"sent back by {who['name']}") + (f": {reason}" if reason else ""))
            self.audit.record(user, "change.withdrawn" if mine else "change.rejected", f"change:{cid}", {"reason": reason}, who["role"])
        return self.get(cid)

    def refresh(self, user, cid):
        """Replay the change on what is live now. An approval was for the old base, so it starts again."""
        who = self.svc._require(user, "change.propose")
        c = self._open(cid, "review", "approved")
        live = self._live()
        draft = self._apply(live["container"], c["edits"]) if c.get("edits") else c["container"]
        body = self._weigh(live, draft)
        with self.s.tx():
            self._save(c, "review", f"replayed on GTM {live['version']} by {who['name']}", container=draft, approved_by=None, **body)
            self.audit.record(user, "change.replayed", f"change:{cid}", {"base": live["version"], "verdict": body["effect"]["verdict"]}, who["role"])
        return self.get(cid)

    def export(self, user, cid):
        """The import file for GTM, only once it is approved."""
        who = self.svc._require(user, "change.propose")
        c = self._open(cid, "approved")
        self.audit.record(user, "change.exported", f"change:{cid}", {"hash": c["hash"][:12]}, who["role"])
        return copy.deepcopy(c["container"])

    # ------------------------------------------------------------------ the guard
    def poll(self):
        """Queue a check when a version nobody has looked at is live. Cheap enough for every tick."""
        live = self.live()
        if live and self.s.get("release", live["version"]) is None:
            return self.svc.jobs.enqueue("release.check", {"version": live["version"]}, key=f"release:{live['version']}")
        return None

    def check(self, p):
        """One new live version: approved, a return to an earlier one, or something nobody reviewed."""
        live = self._live()
        version = live["version"]
        if version != p["version"] or self.s.get("release", version):
            return {"skipped": f"GTM {version} is live"}
        mark, now = content_hash(live["container"]), self.s.clock()
        known = next((v for v in self.svc.adapters["GTM API"].call("versions") or [] if str(v["id"]) == version), {})
        rel = {"version": version, "name": known.get("name") or live["name"] or f"Version {version}", "by": known.get("by", ""), "at": known.get("published_at") or now, "seen": now, "hash": mark}
        past = self.s.list("release")
        same_content = [c for c in reversed(self.s.list("change")) if c["hash"] == mark]
        change = next((c for want in ("approved", "review") for c in same_content if c["_status"] == want), None)
        same = next((r for r in reversed(past) if r["hash"] == mark), None)
        effect = None
        if past:
            before = self.s.get("container", past[-1]["version"])
            if self.s.get("session", "latest"):
                effect = summary(self.svc.replay(before["container"], live["container"]))
            rel["lines"] = [containers.describe(d) for d in containers.diff(before["container"], live["container"])][:200]
        status = "first" if not past else "approved" if change and change["_status"] == "approved" else "return" if same else "unapproved"
        rel.update(change=change and change["id"], returns_to=same["version"] if status == "return" else None, effect=effect)
        with self.s.tx():
            self.s.put("release", version, rel, status=status)
            self.s.put("container", version, {"container": live["container"]})
            if status == "approved":
                self._save(change, "live", f"live as GTM {version}", version=version)
            self.audit.record("system", f"release.{status}", f"gtm:{version}", {"name": rel["name"], "by": rel["by"], "change": rel["change"], "verdict": effect and effect["verdict"]})
            if status == "unapproved":
                bad = [f["title"] for f in effect["introduced"]] + [f"{x['vendor']} gets {len(x['events'])} events without permission" for x in effect["leaks"]] if effect else []
                self.svc.notify(f"GTM {version} ({rel['name']}) went live without review." + (f" It brings: {'; '.join(bad[:5])}." if bad else ""), f"notify:release:{version}")
                self.svc.emit("release.unapproved", {"version": version, "name": rel["name"], "verdict": effect and effect["verdict"], "introduced": bad[:20]}, f"release:{version}")
        return {"version": version, "status": status}
