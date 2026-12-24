(function () {
  "use strict";
  const T = globalThis.Tally, D = JSON.parse(document.getElementById("data").textContent);
  const app = document.getElementById("app"), tapeEl = document.getElementById("tape");

  /* ---------------------------------------------------------------- small tools */
  class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
  const esc = s => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const put = v => v instanceof Safe ? v.s : Array.isArray(v) ? v.map(put).join("") : v === false || v === null || v === undefined ? "" : esc(v);
  /* every value placed in a template is escaped unless it is itself a template */
  const html = (parts, ...vals) => new Safe(parts.reduce((a, p, i) => a + put(vals[i - 1]) + p));
  const euro = (c, digits) => (c < 0 ? "−" : "") + "€" + (Math.abs(c) / 100).toLocaleString("en-GB", { minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0 });
  const signed = c => (c > 0 ? "+" : "") + euro(c);
  const many = (n, one, more) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : more || one + "s"}`;
  const memo = f => { const m = new Map(); return (...a) => { const k = a.join("|"); if (!m.has(k)) m.set(k, f(...a)); return m.get(k); }; };
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const say = t => { const el = document.getElementById("say"); el.textContent = t; clearTimeout(say.t); say.t = setTimeout(() => { el.textContent = ""; }, 2600); };
  const SEV = ["critical", "high", "medium", "low"], sevWord = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
  const sev = s => html`<span class="sev ${s}">${sevWord[s]}</span>`;
  const mark = k => html`<span class="mark ${k}"></span>`;
  function save(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const copyText = t => navigator.clipboard ? navigator.clipboard.writeText(t).then(() => say("Copied"), () => say("The browser blocked copying")) : say("The browser blocked copying");

  /* ---------------------------------------------------------------- state and address */
  const VISITORS = Object.keys(D.mix).flatMap(r => Object.keys(D.mix[r]).map(c => `${r}/${c}`));
  const S = { night: 0, visitor: "EEA/accept", list: "events", channel: "all", issues: false, q: "", pick: null, policy: Object.assign({}, D.policy), cell: null,
    base: null, from: null, edits: [], redo: [], file: null, tool: "ga4", days: D.days.map(() => true), cause: null, oq: "", shown: 50, ticket: null, open: false };
  const VIEWS = ["session", "consent", "container", "revenue", "monitor", "settings"];
  const NAMES = { session: "Session", consent: "Consent", container: "Container", revenue: "Revenue", monitor: "Monitor", settings: "Settings" };
  /* addresses from before the redesign */
  const OLD = { overview: "session", timeline: "session", funnel: "session", findings: "session?list=issues", checklist: "session?list=issues", meta: "session?channel=meta", gtm: "container?base=40",
    compare: "monitor", monitoring: "monitor", admin: "settings/jobs", plan: "settings/plan" };
  let view = "session", tab = "plan";
  const versions = Object.keys(D.containers).map(Number);

  function read() {
    let h = location.hash.slice(1);
    try { h = decodeURIComponent(h); } catch (e) { h = ""; }
    const old = /^finding\/([A-Z]-\d+)$/.exec(h);
    if (old) { S.night = 0; S.visitor = "EEA/accept"; h = old[1][0] === "G" ? "container?base=40" : `session?issue=${old[1]}`; history.replaceState(null, "", "#" + h); }
    else if (own(OLD, h)) { h = OLD[h]; history.replaceState(null, "", "#" + h); }
    const [path, query] = h.split(/\?(.*)/s), [v, sub] = path.split("/"), q = new URLSearchParams(query || "");
    view = VIEWS.includes(v) ? v : "session";
    tab = own(TABS, sub || "") ? sub : "plan";
    const night = Number(q.get("night"));
    if (q.has("night") && D.nights[night]) S.night = night;
    if (VISITORS.includes(q.get("visitor"))) S.visitor = q.get("visitor");
    if (view === "session") {
      if (q.has("list")) S.list = q.get("list") === "issues" ? "issues" : "events";
      if (["push", "ga4", "meta", "all"].includes(q.get("channel"))) S.channel = q.get("channel");
      if (q.has("issue")) { const f = issues().find(x => x.id === q.get("issue") || x.key === q.get("issue")); if (f) { S.pick = f.row || "issue:" + f.key; S.open = true; } }
    }
    if (view === "container" && q.has("base")) {
      const base = Number(q.get("base")), from = q.get("from");
      if (versions.includes(base)) { S.base = base; S.from = versions.includes(Number(from)) ? Number(from) : null; S.redo = []; if (S.file && from !== "file") S.file = null; }
      try { const e = JSON.parse(q.get("edits") || "[]"); T.apply(start(), e); S.edits = e.slice(0, 200); } catch (e) { S.edits = []; }
    }
  }
  /* keep the address in step, so a reload or a shared link opens the same thing */
  function write() {
    const q = new URLSearchParams();
    let p = view;
    if (view === "session") {
      if (S.night) q.set("night", S.night);
      if (S.visitor !== "EEA/accept") q.set("visitor", S.visitor);
      if (S.list === "issues") q.set("list", "issues");
      if (S.channel !== "all") q.set("channel", S.channel);
    } else if (view === "container") {
      q.set("base", base());
      if (S.file) q.set("from", "file"); else if (S.from) q.set("from", S.from);
      if (S.edits.length && !S.file) q.set("edits", JSON.stringify(S.edits));
    } else if (view === "settings") p += "/" + tab;
    const h = "#" + p + (String(q) ? "?" + q : "");
    if (h !== location.hash) history.replaceState(null, "", h);
  }

  /* ---------------------------------------------------------------- what a visitor's session looks like */
  const run = memo((shop, version, visitor) => T.simulate(D.containers[version], D.sessions[shop][visitor]));
  const night = () => D.nights[S.night];
  const session = () => run(night().shop, night().version, S.visitor);
  const lintOf = memo((shop, version) => T.lint(D.containers[version], run(shop, version, "EEA/accept"), D.plan));
  const VENDOR = { ga4: "GA4", meta: "Meta", push: "Data layer" };

  function findingsOf(shop, version, visitor) {
    const cap = run(shop, version, visitor), policy = S.policy[cap.region], j = T.judge(cap, policy), leaks = new Set(j.ga4.leaks.map(x => x.step + "|" + x.event));
    /* the plan rules know only granted and denied; the region decides whether denied matters */
    const out = T.audit(cap, D.plan).findings.filter(f => f.rule !== "consent_leak" || leaks.has(f.step + "|" + f.event));
    if (visitor.endsWith("/accept")) T.capi(cap, D.server).findings.forEach((f, i) => out.push(Object.assign({ id: "M-" + String(i + 1).padStart(2, "0") }, f)));
    j.meta.leaks.forEach((x, i) => out.push({ id: "C-" + String(i + 1).padStart(2, "0"), rule: "meta_consent", severity: "critical", step: x.step, event: x.event, title: `Meta ${x.event} sent without ad consent`,
      detail: `This visitor didn't allow advertising cookies, and the pixel still sent ${x.event}.`, fix: "Make the Meta base tag wait for ad_storage.", evidence: {} }));
    const lint = lintOf(shop, version);
    out.forEach(f => {
      f.key = T.keyOf(f);
      f.causes = lint.filter(g => g.explains.includes(`${f.rule}:${f.event}`) || (f.rule === "meta_consent" && g.rule === "gtm_consent_setting" && g.evidence.type === "html"));
      f.ticket = D.tickets.find(t => t.fp === f.key);
      f.area = D.areas[f.rule] || "Consent";
    });
    return out.sort((a, b) => SEV.indexOf(a.severity) - SEV.indexOf(b.severity));
  }

  /* rows in the order things happened */
  function rowsOf(cap, found) {
    const rows = [], total = cap.steps.reduce((a, s) => a + s.end, 0);
    let offset = 0;
    cap.steps.forEach(s => {
      rows.push({ id: "step:" + s.step, kind: "step", step: s.step, page: s.page, from: offset, to: offset + s.end });
      const at = t => offset + t, push = r => rows.push(Object.assign({ step: s.step, from: offset, to: offset + s.end, found: [] }, r));
      s.dataLayer.forEach((p, i) => {
        if (p.event) push({ id: `${s.step}:p${i}`, kind: "push", name: p.event, at: at(s.times[i]), consent: s.consent[i], i, body: T.redact(p, D.plan) });
        s.hits.forEach((h, n) => { if (h.push === i) push({ id: `${s.step}:g${n}`, kind: "ga4", name: h.en, at: at(h.t), consent: h.consent, i, tag: h.tag, body: T.redact(Object.assign({ event: h.en }, h.params), D.plan), sub: true }); });
        s.pixel.forEach((x, n) => { if (x.push === i) push({ id: `${s.step}:m${n}`, kind: "meta", name: x.event_name, at: at(x.t), consent: x.consent, i, eventId: x.event_id, body: Object.assign({ event_id: x.event_id }, x.params) }); });
      });
      found.filter(f => f.step === s.step && f.rule === "missing_event").forEach(f => push({ id: `${s.step}:n${f.event}`, kind: "none", name: f.event, at: offset + s.end }));
      offset += s.end;
    });
    found.forEach(f => {
      const kind = { consent_leak: "ga4", duplicate_event: "ga4", capi_dedup: "meta", meta_consent: "meta", missing_event: "none" }[f.rule] || "push";
      const mine = rows.filter(r => r.found && r.step === f.step && r.kind === kind && r.name === f.event && (f.rule !== "consent_leak" || r.consent !== "granted"));
      const on = f.rule === "duplicate_event" || mine.length < 2 ? mine : mine.slice(0, 1);
      on.forEach(r => r.found.push(f));
      f.row = on.length ? on[on.length - 1].id : null;
    });
    return { rows, total };
  }
  const model = () => { const cap = session(), found = findingsOf(night().shop, night().version, S.visitor); return Object.assign({ cap, found }, rowsOf(cap, found)); };
  const issues = () => model().found;

  /* ---------------------------------------------------------------- session */
  /* the week: health as a trace and GTM releases as flags. On Revenue it picks days, elsewhere it picks the audit */
  const FIRST = 2, WEEK = 168, along = h => (100 * Math.max(0, Math.min(h - FIRST, WEEK)) / WEEK).toFixed(2) + "%";
  function tape() {
    const rev = view === "revenue", per = D.days.map((d, i) => books(D.orders.filter(o => dayOf(o) === i))), gap = b => Math.round(100 * (b.reported / b.net - 1)), step = v => v.map((y, i) => `${i ? "L" : "M"}${i * 100} ${y.toFixed(1)}H${(i + 1) * 100}`).join("");
    const line = rev ? step(per.map(b => 16 - 18 * (b.reported / b.net - 1))) : step(D.nights.map(n => 30 - 0.3 * n.health));
    return html`${D.nights.map((n, i) => { const g = gap(per[i]), [d, num] = n.night.split(" "), on = rev ? S.days[i] : i === (view === "container" ? D.nights.findIndex(x => x.version === base()) : S.night);
      return html`<button type="button" class="n" data-act="${rev ? "day" : "openNight"}" data-v="${i}" data-k="tape-${i}" aria-pressed="${String(on && view !== "monitor" && view !== "settings")}" aria-label="${n.night}, ${rev ? `difference ${g}%` : `health ${n.health}`}"><span>${d}<i style="font-style:normal"> ${num}</i></span><b class="${rev ? Math.abs(g) > 15 ? "bad" : "" : n.cause ? "bad" : ""}">${rev ? (g > 0 ? "+" : g < 0 ? "−" : "") + Math.abs(g) + "%" : n.health}</b></button>`; })}
      <svg viewBox="0 0 700 30" preserveAspectRatio="none" aria-hidden="true">${rev ? html`<path class="shop" d="M0 16H700"/>` : ""}<path d="${line}"/></svg>
      ${D.releases.map(r => html`<button type="button" class="flag ${D.nights.some(n => n.cause === r.version) ? "bad" : ""}" style="left:${along(r.at)}" data-act="ticket" data-v="gtm:${r.version}" data-k="flag-${r.version}" aria-label="GTM ${r.version}, ${r.name}">${r.version}</button>`)}`;
  }
  const visitorSelects = () => { const [r, c] = S.visitor.split("/"); return html`<label>Visitor <select data-on="region" aria-label="Region">${Object.keys(D.mix).map(k => html`<option value="${k}" ${k === r ? "selected" : ""}>${D.regions[k]}</option>`)}</select></label>
    <select data-on="choice" aria-label="Consent choice">${Object.keys(D.mix[r]).map(k => html`<option value="${k}" ${k === c ? "selected" : ""}>${D.choices[k]}</option>`)}</select>`; };
  const seg = (key, now, items, label) => html`<div class="seg" role="group" aria-label="${label}">${items.map(([v, l]) => html`<button type="button" data-act="${key}" data-v="${v}" aria-pressed="${String(v === now)}" data-k="${key}-${v}">${l}</button>`)}</div>`;
  const pct = (x, total) => (3 + 95 * x / total).toFixed(3) + "%", wide = (x, total) => (95 * x / total).toFixed(3) + "%";

  function sessionView() {
    const m = model(), counts = T.countOf(m.found), hits = m.rows.filter(r => r.kind === "ga4").length, px = m.rows.filter(r => r.kind === "meta").length;
    const q = S.q.trim().toLowerCase();
    let rows = m.rows.filter(r => r.kind === "step" || ((S.channel === "all" || r.kind === S.channel || (r.kind === "none" && S.channel === "push")) && (!S.issues || r.found.length) &&
      (!q || r.name.toLowerCase().includes(q) || JSON.stringify(r.body || "").toLowerCase().includes(q))));
    rows = rows.filter((r, i) => r.kind !== "step" || (rows[i + 1] && rows[i + 1].kind !== "step"));
    if (!S.pick || !(m.rows.some(r => r.id === S.pick) || m.found.some(f => "issue:" + f.key === S.pick))) S.pick = (m.found.find(f => f.row) || {}).row || (m.rows[1] || {}).id;
    const body = S.list === "issues" ? issueTable(m.found) : eventTable(rows, m.total);
    return html`<h1 class="skip">Session</h1><div class="bar">${visitorSelects()}
      <span class="push"></span>${seg("list", S.list, [["events", "Events"], ["issues", `Issues ${m.found.length}`]], "Show")}
      ${S.list === "events" ? html`${seg("channel", S.channel, [["all", "All"], ["push", "Data layer"], ["ga4", "GA4"], ["meta", "Meta"]], "Channel")}
      <input type="search" data-on="q" data-k="q" value="${S.q}" placeholder="Event or value" aria-label="Search events" size="14">` : html`<button type="button" class="btn" data-act="copyIssues">Copy as Markdown</button>`}</div>
      <div class="facts"><span>Health <b>${T.health(counts)}</b></span>${SEV.filter(s => counts[s]).map(s => html`<span>${sev(s)} <b>${counts[s]}</b></span>`)}<span>GA4 hits <b>${hits}</b></span><span>Meta events <b>${px}</b></span><span>${(m.total / 1000).toFixed(1)} s over ${many(m.cap.steps.length, "page")}</span></div>
      <div class="split sheet drawer ${S.open ? "open" : ""}"><div class="pane" data-scroll="list">${body}</div><aside class="side" data-scroll="side" aria-label="Details">${inspector(m)}</aside></div>`;
  }
  function eventTable(rows, total) {
    const ticks = []; for (let t = 0; t < total; t += 500) ticks.push(t);
    if (!rows.length) return html`<p class="empty">No events match. <button type="button" class="link" data-act="clear">Clear the filters</button></p>`;
    return html`<table class="wf stick"><thead><tr><th class="c-name">Event</th><th class="c-ch">Channel</th><th class="c-con">Consent</th><th class="c-iss">Issue</th><th class="c-wf"><div class="axis">${ticks.map(t => html`<span style="left:${pct(t, total)}">${t / 1000}${t ? "" : " s"}</span>`)}</div></th></tr></thead><tbody>
      ${rows.map(r => {
        const band = html`<i style="left:${pct(r.from, total)};width:${wide(r.to - r.from, total)}"></i>`;
        if (r.kind === "step") return html`<tr class="step"><td class="c-name">${r.step[0].toUpperCase() + r.step.slice(1)}<span class="path">${r.page}</span></td><td class="c-ch"></td><td class="c-con"></td><td class="c-iss"></td><td class="c-wf"><div class="lane">${band}</div></td></tr>`;
        const state = r.kind === "meta" || r.kind === "ga4" ? r.consent : r.kind === "push" ? r.consent.analytics_storage : "";
        return html`<tr class="ev ${r.id === S.pick ? "on" : ""}" data-act="pick" data-v="${r.id}"><td class="c-name ${r.sub ? "sub" : ""}"><button type="button" class="rowbtn" data-k="row-${r.id}" ${r.id === S.pick ? html`aria-current="true"` : ""}>${mark(r.kind)}<span>${r.name}</span></button></td>
          <td class="c-ch muted">${r.kind === "none" ? "Missing" : VENDOR[r.kind]}</td><td class="c-con ${r.kind !== "push" && state === "denied" ? "crit" : "muted"}">${state}</td>
          <td class="c-iss">${r.found.length ? html`<span class="sev ${r.found[0].severity}"><span class="issue">${short(r.found[0])}</span></span>${r.found.length > 1 ? html` <span class="muted">+${r.found.length - 1}</span>` : ""}` : ""}</td>
          <td class="c-wf"><div class="lane">${band}<span class="mark ${r.kind}" style="left:${pct(r.at, total)}"></span></div></td></tr>`;
      })}</tbody></table>`;
  }
  const SHORT = { consent_leak: "Sent before consent", pii: "Personal data", duplicate_event: "Sent twice", misnamed_event: "Wrong name", missing_event: "Never fires", missing_param: "Missing parameter", wrong_type: "Wrong type", item_incomplete: "Incomplete item",
    unplanned_param: "Not in the plan", event_name_format: "Invalid name", capi_dedup: "Counted twice by Meta", meta_consent: "Sent without consent" };
  const short = f => SHORT[f.rule] || f.title;
  const cap1 = s => s.charAt(0).toUpperCase() + s.slice(1);
  function issueTable(found) {
    const lint = lintOf(night().shop, night().version), latest = D.nights[D.nights.length - 1], later = new Set(findingsOf(latest.shop, latest.version, S.visitor).map(f => f.key));
    const row = f => html`<tr class="ev ${S.pick === (f.row || "issue:" + f.key) ? "on" : ""}" data-act="pick" data-v="${f.row || "issue:" + f.key}"><td>${sev(f.severity)}</td><td><button type="button" class="link" data-k="iss-${f.key}">${cap1(f.title)}</button></td><td class="hide-s">${f.step}</td><td class="hide-s">${f.area}</td>
      <td class="hide-s nowrap">${f.ticket ? f.ticket.key : ""}</td><td class="nowrap">${S.night === D.nights.length - 1 ? "Open" : later.has(f.key) ? "Still open" : html`<span class="good">Fixed</span>`}</td></tr>`;
    return html`<table class="stick wfi"><thead><tr><th>Severity</th><th>Issue</th><th class="hide-s">Page</th><th class="hide-s">Where to fix</th><th class="hide-s">Ticket</th><th>By ${latest.night}</th></tr></thead><tbody>
      ${found.length ? found.map(row) : html`<tr><td colspan="6">No issues for this visitor.</td></tr>`}</tbody></table>
      <p style="padding:12px 20px"><a href="#container?base=${night().version}">${many(lint.length, "problem")} in GTM ${night().version}</a></p>`;
  }

  function inspector(m) {
    const r = m.rows.find(x => x.id === S.pick), lone = m.found.find(f => "issue:" + f.key === S.pick), found = r ? r.found || [] : lone ? [lone] : [];
    const close = html`<button type="button" class="icon closer" data-act="close" aria-label="Close details"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M3 3l10 10M13 3 3 13" stroke="currentColor" stroke-width="1.6"/></svg></button>`;
    if (!r) return html`<div class="trio"><div><header><h1>${lone ? lone.event : "Nothing selected"}</h1>${close}</header>${found.map(finding)}</div></div>`;
    const s = m.cap.steps.find(x => x.step === r.step);
    return html`<div class="trio"><div><header><h1 class="mono">${r.name}</h1>${close}</header><div class="meta-line">${r.kind === "none" ? "Planned event" : VENDOR[r.kind]} on ${r.step}${r.kind === "none" ? "" : `, ${Math.round(r.at - r.from)} ms`}</div>
      ${found.map(finding)}</div><div>${r.kind === "none" ? html`<p class="muted">Nothing was sent.</p>` : payload(r)}</div><div>${trace(r, s, m)}</div></div>`;
  }
  /* a recorded explanation holds only for the fix it was written about */
  const wordsFor = (key, fix) => { const x = D.explanations[key]; return x && x.fix === fix ? x : {}; };
  function finding(f) {
    const x = wordsFor(f.key, f.fix);
    return html`<div class="finding"><div class="sev ${f.severity}"><span class="t">${cap1(f.title)}</span></div><p>${x.text || f.detail}</p>
      <dl><dt>Fix</dt><dd>${f.fix}</dd>${f.causes.map(g => html`<dt>Cause</dt><dd><a href="#container?base=${night().version}">${g.title}</a></dd>`)}
      ${f.ticket ? html`<dt>Ticket</dt><dd><a href="#monitor" data-act="ticket" data-v="${f.key}">${f.ticket.key}</a>, ${f.ticket.status}</dd>` : ""}</dl>
      ${(x.problems || []).length ? html`<details><summary>Claude's wording was rejected</summary>${x.problems.join("; ")}</details>` : ""}</div>`;
  }
  const show = v => v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v, null, 1).replace(/\n\s*/g, " ");
  function payload(r) {
    const spec = r.kind !== "meta" ? D.plan.events[r.name] : null, lines = [], extra = new Set(D.plan.allowed_extra_params);
    const want = k => ({ string: "text", number: "number", currency: "currency code", items: "items" }[k] || k);
    const body = r.body, keys = Object.keys(body).filter(k => k !== "event");
    if (spec) Object.keys(spec.params).forEach(k => {
      const has = own(body, k), ok = has && T.typeOk(body[k], spec.params[k]);
      if (k === "items" && has && Array.isArray(body[k])) return body[k].forEach((it, i) => Object.keys(D.plan.items_required).forEach(p => {
        const got = it && own(it, p); lines.push([`items[${i}].${p}`, got ? it[p] : undefined, want(D.plan.items_required[p]), !got || !T.typeOk(it[p], D.plan.items_required[p])]); }));
      lines.push([k, body[k], want(spec.params[k]), !ok]);
    });
    keys.filter(k => !spec || !own(spec.params, k)).forEach(k => { const pii = /\*\*\*/.test(show(body[k])); lines.push([k, body[k], pii ? "personal data" : spec && !extra.has(k) ? "not in the plan" : "", pii || Boolean(spec && !extra.has(k) && k !== "consent")]); });
    return html`<section><h2>Payload <button type="button" class="btn small" data-act="copy" data-v="${JSON.stringify(body, null, 2)}">Copy</button></h2>
      ${lines.length ? html`<table class="kv"><thead><tr><th>Key</th><th>Sent</th><th>${spec ? "Plan" : ""}</th></tr></thead><tbody>${lines.map(([k, v, w, bad]) => html`<tr class="${bad ? "bad" : ""}"><td>${k}</td><td>${v === undefined ? "missing" : typeof v === "string" && spec && w === "number" ? JSON.stringify(v) : show(v)}</td><td class="want">${w}</td></tr>`)}</tbody></table>` : html`<p class="muted">No parameters.</p>`}</section>`;
  }
  function trace(r, s, m) {
    const goto = (id, l) => html`<button type="button" class="link mono" data-act="pick" data-v="${id}">${l}</button>`;
    if (r.kind === "push") {
      const hits = m.rows.filter(x => x.step === r.step && x.i === r.i && x.kind === "ga4"), held = s.blocked.filter(b => b.push === r.i && b.vendor === "ga4"), planned = own(D.plan.events, r.name) || r.found.length;
      const list = [...hits.map(h => html`<li>${mark("ga4")}<span>${h.tag} sent ${goto(h.id, h.name)}</span></li>`), ...held.map(b => html`<li>${mark("held")}<span>${b.tag} held back, no analytics consent</span></li>`)];
      if (!list.length && !planned && !/^consent_/.test(r.name)) return "";
      return html`<section><h2>Tags</h2><ul class="trace">${list.length ? list : html`<li class="muted">${r.name === "page_view" ? "The Google tag sends page_view on its own." : "No tag fired on this push."}</li>`}</ul></section>`;
    }
    if (r.kind === "ga4") { const p = m.rows.find(x => x.step === r.step && x.i === r.i && x.kind === "push"); return html`<section><h2>Sent by</h2><ul class="trace"><li>${mark("push")}<span>${r.tag}${p ? html`, on ${goto(p.id, p.name)}` : ""}</span></li></ul></section>`; }
    if (r.kind === "meta") {
      if (!S.visitor.endsWith("/accept")) return "";
      const x = T.capi(m.cap, D.server).rows.find(y => y.event === r.name && y.step === r.step && y.browser_id === r.eventId);
      return x && html`<section><h2>Server event</h2><table class="kv"><tbody><tr><td>Pixel ID</td><td>${x.browser_id || "none"}</td></tr><tr class="${x.status === "counted twice" ? "bad" : ""}"><td>Server ID</td><td>${x.server_id || "none"}</td></tr><tr><td>Meta counts</td><td>${x.status === "counted twice" ? "2 events" : "1 event"}</td></tr></tbody></table></section>`;
    }
    return "";
  }

  /* ---------------------------------------------------------------- consent */
  function strokes(cap, vendor, policy) {
    const need = vendor === "ga4" ? "analytics_storage" : "ad_storage", out = [];
    cap.steps.forEach(s => {
      const answers = [{}]; let now = {};
      s.dataLayer.forEach(p => { if (/^consent_/.test(p.event || "") && p.consent) now = Object.assign({}, now, p.consent); answers.push(now); });
      const ok = i => T.allowed(policy, vendor, answers[i + 1], cap.gpc), sent = vendor === "ga4" ? s.hits.map(h => [h.en, h.push]) : s.pixel.map(x => [x.event_name, x.push]), names = new Set(sent.map(x => x[0])), seen = new Set();
      const all = sent.map(([e, i]) => ({ i, e, k: ok(i) ? "sent" : "leak" }));
      s.blocked.filter(b => b.vendor === vendor && !names.has(b.event) && !seen.has(b.event) && seen.add(b.event)).forEach(b => {
        const lost = s.blocked.some(x => x.vendor === vendor && x.event === b.event && ok(x.push));
        all.push({ i: b.push, e: b.event, k: lost ? "lost" : "held" });
      });
      all.sort((a, b) => a.i - b.i).forEach(x => out.push({ k: x.k, step: s.step, event: x.e, need }));
    });
    return out;
  }
  const WORD = { sent: "Sent", leak: "Sent without permission", held: "Held back, as it should be", lost: "Held back, though allowed" };
  function consentView() {
    const n = night(), every = VISITORS.map(v => { const cap = run(n.shop, n.version, v), p = S.policy[cap.region]; return { v, share: D.mix[cap.region][cap.choice], ga4: strokes(cap, "ga4", p), meta: strokes(cap, "meta", p) }; });
    const has = (x, k) => [...x.ga4, ...x.meta].some(s => s.k === k), share = k => every.filter(x => has(x, k)).reduce((a, x) => a + x.share, 0);
    const seen = c => Math.round(100 * every.filter(x => T.simulate(c, D.sessions[n.shop][x.v]).steps.some(s => s.hits.some(h => h.en === "purchase"))).reduce((a, x) => a + x.share, 0));
    if (!S.cell) { const w = every.find(x => has(x, "leak")) || every.find(x => has(x, "lost")) || every[0]; S.cell = w.v + "|" + (w.meta.some(s => s.k === "leak") ? "meta" : "ga4"); }
    const [cv, cw] = S.cell.split("|"), cur = every.find(x => x.v === cv);
    const pages = session().steps.map(s => s.step), head = l => html`<b>${l}</b><div class="hd"><div class="pg">${pages.map(p => html`<span>${{ home: "Home", product: "Item", cart: "Cart", checkout: "Pay", purchase: "Done" }[p] || p}</span>`)}</div><span class="res"></span></div>`;
    const cell = (x, w) => { const l = x[w].filter(s => s.k === "leak").length, o = x[w].filter(s => s.k === "lost").length; return html`<button type="button" class="cell" data-act="cell" data-v="${x.v}|${w}" data-k="cell-${x.v}-${w}" aria-pressed="${String(S.cell === x.v + "|" + w)}" aria-label="${D.choices[x.v.split("/")[1]]}, ${VENDOR[w]}">
      <span class="pg ${w}-c" aria-hidden="true">${pages.map(p => html`<span>${x[w].filter(s => s.step === p).map(s => html`<b class="q ${s.k}"></b>`)}</span>`)}</span><span class="res">${l ? html`<span class="crit">${many(l, "leak")}</span>` : ""}${l && o ? ", " : ""}${o ? `${o} lost` : ""}${!l && !o ? html`<span class="muted">OK</span>` : ""}</span></button>`; };
    return html`<h1 class="skip">Consent</h1><div class="bar"><span>GTM ${n.version}, ${n.night}</span><span class="push"></span><a class="btn main" href="#container?base=${n.version}&edits=${encodeURIComponent(JSON.stringify(recover(n.version)))}">Preview regional defaults</a></div>
      <div class="facts"><span class="${share("leak") ? "alarm" : ""}">Buyers with a leak <b>${Math.round(100 * share("leak"))}%</b></span><span>Buyers with lost events <b>${Math.round(100 * share("lost"))}%</b></span><span>Orders GA4 sees <b>${seen(D.containers[n.version])}%</b>, with regional defaults <b>${seen(T.apply(D.containers[n.version], recover(n.version)))}%</b></span></div>
      <div class="split sheet ${S.open ? "open" : ""}"><div class="pane" data-scroll="list"><table class="matrix stick"><thead><tr><th>Visitor</th><th class="num hide-s">Buyers</th><th style="width:38%">${head("GA4")}</th><th style="width:38%">${head("Meta")}</th></tr></thead><tbody>
      ${Object.keys(D.regions).map(r => html`<tr class="region"><td colspan="4">${D.regions[r]}<label>Rule <select data-on="policy" data-r="${r}" data-k="pol-${r}">${[["opt-in", "Opt-in"], ["opt-out", "Opt-out"], ["notice", "Notice only"]].map(([v, l]) => html`<option value="${v}" ${S.policy[r] === v ? "selected" : ""}>${l}</option>`)}</select></label></td></tr>
        ${every.filter(x => x.v.startsWith(r + "/")).map(x => html`<tr><td>${D.choices[x.v.split("/")[1]]}</td><td class="num hide-s">${(100 * x.share).toFixed(1)}%</td><td>${cell(x, "ga4")}</td><td>${cell(x, "meta")}</td></tr>`)}`)}</tbody></table>
      <div class="key">${Object.keys(WORD).map(k => html`<span><b class="q ${k}"></b>${WORD[k]}</span>`)}</div></div>
      <aside class="side" aria-label="Details"><header><h1>${D.choices[cv.split("/")[1]]}, ${VENDOR[cw]}</h1><button type="button" class="icon closer" data-act="close" aria-label="Close details">✕</button></header><div class="meta-line">${D.regions[cv.split("/")[0]]}</div>
      <p><a class="btn small" href="#session?night=${S.night}&visitor=${cv}">Open session</a></p>
      ${["leak", "lost", "sent", "held"].map(k => { const l = cur[cw].filter(s => s.k === k); return l.length ? html`<h3 class="${k === "leak" ? "crit" : ""}">${WORD[k]} (${l.length})</h3><ul class="list">${l.map(s => html`<li><code>${s.event}</code> <span class="muted">${s.step}</span></li>`)}</ul>` : ""; })}</aside></div>`;
  }
  /* defaults that follow each region's rule */
  const recover = v => Object.keys(D.regions).filter(r => S.policy[r] !== "opt-in").map(r => ({ do: "default", region: r, analytics_storage: "granted", ad_storage: "granted" })).concat({ do: "gpc", on: true })
    .concat(v === 40 ? [{ do: "wait", tag: "1" }, { do: "wait", tag: "9" }] : []);

  /* ---------------------------------------------------------------- container */
  const base = () => S.base || night().version;
  const start = () => S.file ? S.file.container : D.containers[S.from || base()];
  const shopOf = v => v === 40 ? "shop" : "shop-fixed";
  function fixesFor(g, c) {
    const cv = c.containerVersion, tag = n => (cv.tag.find(t => t.name === n) || {}).tagId;
    if (g.rule === "gtm_duplicate_tag") return ["Pause the copy", [{ do: "pause", tag: tag(g.evidence.tags[g.evidence.tags.length - 1]) }]];
    if (g.rule === "gtm_dead_trigger" && g.evidence.site_pushes) return [`Listen for ${g.evidence.site_pushes}`, [{ do: "listen", trigger: cv.trigger.find(t => t.name === g.evidence.trigger).triggerId, event: g.evidence.site_pushes }]];
    if (g.rule === "gtm_missing_tag") return ["Add the tag", [{ do: "send", event: g.evidence.planned_event }]];
    if (g.rule === "gtm_pii_param") return ["Stop sending it", [{ do: "unmap", tag: tag(g.evidence.tag), param: g.evidence.parameter }]];
    if (g.rule === "gtm_consent_setting") return ["Wait for consent", [{ do: "wait", tag: tag(g.evidence.tag) }]];
    if (g.rule === "gtm_unused") return ["Remove", [{ do: "tidy" }]];
    return null;
  }
  const STATUS = { NEEDED: "Waits for consent", NOT_NEEDED: "Ignores consent", NOT_SET: "" };
  function containerView() {
    const from = D.containers[base()], draft = T.apply(start(), S.edits), sessions = D.sessions[shopOf(base())];
    const p = T.preview(from, draft, sessions, D.plan, D.server, S.policy, D.mix), changes = T.diff(from, draft), lint = T.lint(draft, sessions["EEA/accept"], D.plan), cv = draft.containerVersion;
    const trig = Object.fromEntries(cv.trigger.map(t => [t.triggerId, t])), changed = new Set(changes.map(c => c.kind + c.name)), avg = D.orders.reduce((a, o) => a + o[2], 0) / D.orders.length, weekly = x => euro(x / 100 * avg * D.orders.length);
    const src = S.file ? "file" : String(S.from || "");
    const pushed = [...new Set(sessions["EEA/accept"].steps.flatMap(s => s.dataLayer.map(x => x.event)).filter(e => e && !/^(gtm\.|consent_)/.test(e)))];
    const defs = r => T.defaults(cv, r, false), gpc = cv.tag.some(t => t.type === "cvt_consent_default" && T.param(t, "honourGpc") === "true");
    const delta = (l, a, b, better, f) => html`<tr><th>${l}</th><td class="num">${f ? f(a) : a}</td><td class="num ${a === b ? "" : (better === "up" ? b > a : better === "down" ? b < a : null) === null ? "" : (better === "up" ? b > a : b < a) ? "good" : "crit"}"><b>${f ? f(b) : b}</b></td></tr>`;
    const li = (t, xs) => xs.length ? html`<h3>${t} (${xs.length})</h3><ul class="list">${xs}</ul>` : "";
    const leakRows = [...p.new_leaks.reduce((m, x) => { const k = x.visitor + "|" + x.vendor; return m.set(k, (m.get(k) || []).concat(x.event)); }, new Map())];
    const before = p.before.hits.map(h => h.slice(0, 3).join("|")), after = p.after.hits.map(h => h.slice(0, 3).join("|")), minus = (a, b) => { const r = b.slice(); return a.filter(x => { const i = r.indexOf(x); if (i < 0) return true; r.splice(i, 1); return false; }); };
    const hitRow = (x, s) => { const [step, en, tag] = x.split("|"); return html`<li>${s} <code>${en}</code> <span class="muted">${step}, ${tag}</span></li>`; };
    return html`<h1 class="skip">Container</h1><div class="bar"><label>Live <select data-on="base" data-k="base">${versions.map(v => html`<option value="${v}" ${v === base() ? "selected" : ""}>GTM ${v}</option>`)}</select></label>
      <label>Proposed <select data-on="from" data-k="from"><option value="" ${src === "" ? "selected" : ""}>Edit the live version</option>${versions.filter(v => v !== base()).map(v => html`<option value="${v}" ${src === String(v) ? "selected" : ""}>GTM ${v}${(D.releases.find(r => r.version === v) || {}).name ? ", " + D.releases.find(r => r.version === v).name : ""}</option>`)}${S.file ? html`<option value="file" selected>${S.file.name}</option>` : ""}</select></label>
      <label class="btn" tabindex="0" data-act="open" data-k="open">Open export<input type="file" accept="application/json,.json" data-on="file" hidden></label>
      <span class="push"></span><button type="button" class="btn" data-act="undo" data-k="undo" ${S.edits.length ? "" : "disabled"}>Undo</button><button type="button" class="btn" data-act="redo" data-k="redo" ${S.redo.length ? "" : "disabled"}>Redo</button>
      <button type="button" class="btn" data-act="download">Download for GTM</button></div>
      <div class="split"><div class="pane" data-scroll="list">
      <div class="block"><h2>Problems ${lint.length}${lint.some(g => fixesFor(g, draft)) ? html` <button type="button" class="btn small main" data-act="fixall" data-k="fixall">Fix all</button>` : ""}</h2><table><tbody>${lint.length ? lint.map((g, i) => { const f = fixesFor(g, draft); return html`<tr class="fixrow"><td style="width:104px">${sev(g.severity)}</td><td>${cap1(g.title)}</td><td class="num">${f ? html`<button type="button" class="btn small" data-act="edit" data-v="${JSON.stringify(f[1])}" data-k="fix-${i}">${f[0]}</button>` : html`<span class="muted">Fix in the site</span>`}</td></tr>`; }) : html`<tr><td>None found.</td></tr>`}</tbody></table></div>
      <div class="block"><h2>Tags ${cv.tag.length}</h2><div class="scroll"><table><thead><tr><th>Tag</th><th>Fires on</th><th class="hide-s">Sends</th><th class="hide-s">Consent</th><th></th></tr></thead><tbody>
      ${cv.tag.map(t => { const ids = t.firingTriggerId || [], st = (t.consentSettings || {}).consentStatus || "NOT_SET", ev = T.param(t, "eventName");
        return html`<tr class="fixrow ${t.paused ? "paused" : ""}"><td><span class="nm">${t.name}</span>${changed.has("tag" + t.name) ? html` <span class="muted">changed</span>` : ""}</td>
        <td>${ids.map(i => trig[i] ? trig[i].type === "CUSTOM_EVENT" ? html`<select data-on="listen" data-t="${i}" data-k="tr-${t.tagId}-${i}" aria-label="Event for ${trig[i].name}">${[...new Set([T.triggerEvent(trig[i]), ...pushed, ...Object.keys(D.plan.events)])].filter(Boolean).map(e => html`<option ${e === T.triggerEvent(trig[i]) ? "selected" : ""}>${e}</option>`)}</select> ` : html`<span>${trig[i].name}</span> ` : html`<span>${{ "2147479553": "All pages", "2147479572": "Consent start", "2147479573": "Initialization" }[i] || i}</span> `)}</td>
        <td class="hide-s">${ev ? html`<code>${ev}</code>` : ""}${T.table(t, "eventSettingsTable").map(r => html`<div><code class="muted">${r.parameter} = ${r.parameterValue}</code></div>`)}</td>
        <td class="hide-s nowrap ${st === "NOT_NEEDED" ? "crit" : ""}">${t.type === "cvt_consent_default" ? "" : STATUS[st] || (["gaawe", "googtag"].includes(t.type) ? "Built-in check" : html`<span class="crit">None</span>`)}</td>
        <td class="num">${t.type === "cvt_consent_default" ? "" : html`<button type="button" class="btn small" data-act="edit" data-v="${JSON.stringify([{ do: t.paused ? "resume" : "pause", tag: t.tagId }])}" data-k="p-${t.tagId}">${t.paused ? "Resume" : "Pause"}</button>`}</td></tr>`; })}</tbody></table></div></div>
      <div class="block"><h2>Consent before the visitor answers</h2><table><thead><tr><th>Region</th><th>Analytics</th><th>Ads</th></tr></thead><tbody>${Object.keys(D.regions).map(r => { const d = defs(r); return html`<tr class="fixrow"><td>${D.regions[r]}</td>${["analytics_storage", "ad_storage"].map(k => html`<td><select data-on="default" data-r="${r}" data-s="${k}" data-k="d-${r}-${k}" aria-label="${D.regions[r]}, ${k === "ad_storage" ? "ads" : "analytics"}"><option value="denied" ${d[k] === "denied" ? "selected" : ""}>Denied</option><option value="granted" ${d[k] === "granted" ? "selected" : ""}>Granted</option></select></td>`)}</tr>`; })}
      <tr class="fixrow"><td colspan="3"><label><input type="checkbox" data-on="gpc" data-k="gpc" ${gpc ? "checked" : ""}> Honour Global Privacy Control</label></td></tr></tbody></table></div></div>
      <button type="button" class="mini ${!changes.length ? "same" : p.safe ? "yes" : "no"}" data-act="effect">${!changes.length ? "No changes" : p.safe ? "Safe to publish" : "Don't publish"}<span>Health ${p.before.health} → ${p.after.health}</span></button>
      <aside class="side" id="effect" data-scroll="side" aria-label="Effect of the change"><div class="verdict ${!changes.length ? "same" : p.safe ? "yes" : "no"}" role="status">${!changes.length ? "No changes" : p.safe ? "Safe to publish" : "Don't publish"}</div>
      ${p.not_simulated.length ? html`<p class="crit">Not replayed: ${p.not_simulated.join("; ")}</p>` : ""}
      <table class="ba"><thead><tr><th></th><th class="num">Live</th><th class="num">Proposed</th></tr></thead><tbody>${delta("Health of received data", p.before.health, p.after.health, "up")}
      ${delta("Purchases per 100 orders", p.before.purchases_per_100, p.after.purchases_per_100)}${delta("GA4 revenue per week", p.before.purchases_per_100, p.after.purchases_per_100, "", weekly)}${delta("Events leaked", p.before.leaks.length, p.after.leaks.length, "down")}${delta("Events lost", p.before.losses.length, p.after.losses.length, "down")}</tbody></table>
      ${p.introduced.length || leakRows.length ? html`<h3 class="crit">Breaks (${p.introduced.length + leakRows.length})</h3><ul class="list">${p.introduced.map(f => html`<li>${cap1(f.title)}</li>`)}${leakRows.map(([k, e]) => { const [v, w] = k.split("|"), [r, c] = v.split("/"); return html`<li>${VENDOR[w]} gets ${many(e.length, "event")} without permission: ${D.regions[r]}, ${D.choices[c].toLowerCase()}</li>`; })}</ul>` : ""}
      ${li("Fixes", p.fixed.map(f => html`<li>${cap1(f.title)}</li>`))}
      ${li("Hits that change", [...minus(before, after).map(x => hitRow(x, html`<b class="crit">−</b>`)), ...minus(after, before).map(x => hitRow(x, html`<b class="good">+</b>`))])}
      ${li("Changes", changes.map(c => html`<li>${c.change === "changed" ? c.field === "paused" ? `${c.name}: ${c.to === "yes" ? "paused" : "resumed"}` : c.field === "consent" ? `${c.name}: ${(STATUS[c.to] || "built-in check").toLowerCase()}` : `${c.name}, ${c.field}: ${c.from || "nothing"} → ${c.to || "nothing"}` : `${c.name}: ${c.kind} ${c.change}`}</li>`))}
      ${li("Still open", p.open.map(f => html`<li>${cap1(f.title)}</li>`))}</aside></div>`;
  }
  const edit = es => { S.edits = S.edits.concat(es); S.redo = []; };

  /* ---------------------------------------------------------------- revenue */
  /* order row: id, minute, cents, region, choice, refunded, ga4 count, ga4 causes, meta count, meta causes, duplicate IDs, client ID */
  const LABEL = { ga4: { refund: "Refunds not sent to GA4", duplicate: "Purchase sent twice", value: "Discount missing in GA4", consent: "No analytics consent", held: "Held back, though allowed", missing: "Thank-you page never reached", leak: "Counted without consent" },
    meta: { refund: "Refunds not subtracted by Meta", duplicate: "Pixel and server IDs differ", value: "Discount missing in Meta", consent: "No ad consent", held: "Held back, though allowed", missing: "Never reached Meta", leak: "Counted without ad consent" } };
  const FIXLINK = { duplicate: ["GTM 42", "#container?base=41&from=42"], held: ["Regional defaults", ""], leak: ["Consent", "#consent"] };
  const dayOf = o => Math.floor(o[1] / 1440), col = () => S.tool === "ga4" ? 6 : 8;
  function books(orders) {
    const c = col(), causes = {}; let net = 0, reported = 0;
    orders.forEach(o => { const v = o[5] ? 0 : o[2]; net += v; reported += v; for (const k in o[c + 1]) { const e = o[c + 1][k]; reported += e; causes[k] = causes[k] || { cents: 0, orders: 0 }; causes[k].cents += e; causes[k].orders++; } });
    return { net, reported, causes: Object.keys(causes).map(k => Object.assign({ k }, causes[k])).sort((a, b) => a.cents - b.cents) };
  }
  const picked = () => D.orders.filter(o => S.days[dayOf(o)]);
  function filtered() { const c = col(), q = S.oq.trim().toLowerCase(); return picked().filter(o => (!S.cause || own(o[c + 1], S.cause)) && (!q || o[0].toLowerCase().includes(q))); }
  function clock(min) { return `${D.days[Math.floor(min / 1440)].slice(0, 3)} ${String(Math.floor(min % 1440 / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`; }
  function revenueView() {
    const b = books(picked()), name = VENDOR[S.tool], c = col(), list = filtered();
    let run = b.net; const steps = b.causes.map(x => { const a = run; run += x.cents; return Object.assign({ a, b: run }, x); }), max = Math.max(b.net, b.reported, ...steps.map(x => x.a)) || 1, X = v => (400 * v / max).toFixed(1);
    const bar = (a, z, f) => html`<svg viewBox="0 0 400 14" preserveAspectRatio="none" aria-hidden="true"><rect x="${X(Math.min(a, z))}" width="${Math.max(1.5, X(Math.abs(z - a)))}" y="1" height="12" fill="${f}"/></svg>`;
    const gap = b.net ? Math.round(100 * (b.reported / b.net - 1)) : 0, dup = list.some(o => o[10].length);
    const link = k => { const l = FIXLINK[k]; if (!l) return ""; if (k === "duplicate") { if (S.tool === "meta") return html`<a href="#session?night=0&issue=M-02">Issue</a>`; const old = S.days[0] || S.days[1], late = S.days[3] || S.days[4]; return html`${old ? html`<a href="#container?base=40">GTM 40</a>` : ""}${old && late ? ", " : ""}${late ? html`<a href="${l[1]}">GTM 42</a>` : ""}`; }
      return html`<a href="${l[1] || "#container?base=43&edits=" + encodeURIComponent(JSON.stringify(recover(43)))}">${l[0]}</a>`; };
    return html`<h1 class="skip">Revenue</h1><div class="bar">${seg("tool", S.tool, [["ga4", "GA4"], ["meta", "Meta"]], "Compare with")}<span class="push"></span>
      ${S.tool === "ga4" ? html`<button type="button" class="btn" data-act="refunds" ${dup ? "" : "disabled"} title="GA4 Measurement Protocol events that take the duplicates out">Refund duplicates (${list.reduce((a, o) => a + o[10].length, 0)})</button>` : ""}<button type="button" class="btn" data-act="csv">Export CSV</button></div>
      <div class="pane" style="flex:none"><table class="bridge"><thead><tr><th>${name} against ${many(picked().length, "order")}</th><th class="num">Orders</th><th class="num">Amount</th><th class="b"></th><th class="hide-s">Fix</th></tr></thead><tbody>
      <tr class="total"><td>Shop, after refunds</td><td class="num">${picked().filter(o => !o[5]).length.toLocaleString("en-GB")}</td><td class="num">${euro(b.net)}</td><td class="b">${bar(0, b.net, "var(--line2)")}</td><td class="hide-s"></td></tr>
      ${steps.map(x => html`<tr class="pick ${S.cause === x.k ? "on" : ""}" data-act="cause" data-v="${x.k}"><td><button type="button" class="link" data-k="cause-${x.k}" aria-pressed="${String(S.cause === x.k)}">${LABEL[S.tool][x.k]}</button></td><td class="num">${x.orders}</td><td class="num">${signed(x.cents)}</td><td class="b">${bar(x.a, x.b, x.cents > 0 ? "var(--crit)" : "var(--push)")}</td><td class="hide-s">${link(x.k)}</td></tr>`)}
      <tr class="total"><td>${name} reports</td><td class="num">${picked().reduce((a, o) => a + o[c], 0).toLocaleString("en-GB")}</td><td class="num">${euro(b.reported)} <span class="${Math.abs(gap) > 15 ? "crit" : "muted"}">${gap > 0 ? "+" : gap < 0 ? "−" : ""}${Math.abs(gap)}%</span></td><td class="b">${bar(0, b.reported, `var(--${S.tool})`)}</td><td class="hide-s"></td></tr></tbody></table></div>
      <div class="block"><h2>Orders ${list.length.toLocaleString("en-GB")}${S.cause ? html` <button type="button" class="btn small" data-act="cause" data-v="${S.cause}">${LABEL[S.tool][S.cause]} ✕</button>` : ""}<input type="search" data-on="oq" data-k="oq" value="${S.oq}" placeholder="Order number" aria-label="Search orders" size="14" style="margin-left:auto;font-weight:400"></h2>
      <div class="scroll"><table class="orders"><thead><tr><th>Order</th><th>Time</th><th class="hide-s">Region</th><th class="hide-s">Consent</th><th class="num">Value</th><th class="num">${name} counted</th><th class="num">Difference</th><th>Cause</th></tr></thead><tbody>
      ${list.slice(0, S.shown).map(o => { const d = Object.values(o[c + 1]).reduce((a, x) => a + x, 0); return html`<tr><td class="mono">${o[0]}</td><td>${clock(o[1])}</td><td class="hide-s">${D.regions[Object.keys(D.regions)[o[3]]]}</td><td class="hide-s">${D.choices[o[4]]}</td><td class="num">${euro(o[2], 2)}${o[5] ? html` <span class="muted">refunded</span>` : ""}</td><td class="num">${o[c]}</td><td class="num">${d ? (d > 0 ? "+" : "") + euro(d, 2) : ""}</td><td>${Object.keys(o[c + 1]).map(k => LABEL[S.tool][k]).join(", ")}</td></tr>`; })}</tbody></table></div>
      ${list.length > S.shown ? html`<p style="padding:0 20px"><button type="button" class="btn" data-act="more" data-k="more">Show ${Math.min(200, list.length - S.shown)} more</button></p>` : list.length ? "" : html`<p class="empty">No orders match.</p>`}</div>`;
  }
  const csvCell = v => { let s = String(v); if (/^[=+@\t\r]/.test(s) || (/^-/.test(s) && !/^-\d+(\.\d+)?$/.test(s))) s = "'" + s; return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };

  /* ---------------------------------------------------------------- monitor */
  function monitorView() {
    const at = along, bad = v => D.nights.some(n => n.cause === v), spans = t => {
      const out = []; let open = null;
      t.history.forEach(h => { if (/^(opened|reopened)/.test(h.what)) open = { from: h.at, k: t.severity }; else if (/^risk accepted/.test(h.what)) { out.push(Object.assign(open, { to: h.at })); open = { from: h.at, k: "accepted" }; } else if (/^closed/.test(h.what) && open) { out.push(Object.assign(open, { to: h.at })); open = null; } });
      if (open) out.push(Object.assign(open, { to: FIRST + WEEK }));
      return out;
    };
    const order = { open: 0, accepted: 1, closed: 2 }, tickets = D.tickets.slice().sort((a, b) => order[a.status] - order[b.status] || b.history.length - a.history.length || SEV.indexOf(a.severity) - SEV.indexOf(b.severity));
    if (!S.ticket) S.ticket = (tickets.find(t => t.history.some(h => /^reopened/.test(h.what))) || tickets[0]).fp;
    const cur = tickets.find(t => t.fp === S.ticket), n = k => D.tickets.filter(t => t.status === k).length, rel = S.ticket && S.ticket.startsWith("gtm:") ? D.releases.find(r => "gtm:" + r.version === S.ticket) : null;
    const lane = t => html`<div class="gl">${D.nights.map(x => html`<u style="left:${at(x.at)}"></u>`)}${D.releases.map(r => html`<span class="rel ${bad(r.version) ? "bad" : ""}" style="left:${at(r.at)}"></span>`)}${spans(t).map(s => html`<s class="${s.k}" style="left:${at(s.from)};width:${(100 * (s.to - s.from) / WEEK).toFixed(2)}%"></s>`)}</div>`;
    return html`<h1 class="skip">Monitor</h1><div class="facts"><span>Open <b>${n("open")}</b></span><span>Accepted <b>${n("accepted")}</b></span><span>Closed <b>${n("closed")}</b></span><span>Regressions <b>${D.nights.filter(x => x.cause).length}</b></span></div>
      <div class="split"><div class="pane" data-scroll="list"><table class="gantt"><thead><tr><th class="g-t">Ticket</th><th class="g" style="padding:0"><div class="nights">${D.nights.map(x => html`<span>${x.night.split(" ")[0]}<i style="font-style:normal"> ${x.night.split(" ")[1]}</i></span>`)}</div></th></tr></thead><tbody>
      ${tickets.map(t => html`<tr class="ev ${t.fp === S.ticket ? "on" : ""}" data-act="ticket" data-v="${t.fp}"><td class="t"><button type="button" class="link" data-k="t-${t.fp}">${cap1(t.title)}</button></td><td class="g">${lane(t)}</td></tr>`)}</tbody></table>
      <div class="key"><span>${sev("critical")}</span><span>${sev("high")}</span><span>${sev("medium")}</span><span><span class="gl" style="width:22px;height:14px"><s class="accepted" style="top:1px;width:22px"></s></span>Accepted</span></div></div>
      <aside class="side" aria-label="Details">${rel ? releaseSide(rel) : ticketSide(cur)}</aside></div>`;
  }
  function ticketSide(t) {
    const re = D.nights.find(n => n.cause && n.new.includes(t.fp)), book = D.recon.filter(r => r.flags.some(f => f.explained_by.includes(t.key)));
    return html`<header><h1>${cap1(t.title)}</h1></header><div class="meta-line">${t.key}, ${t.status}</div>
      <div class="finding">${sev(t.severity)}<p>${wordsFor(t.fp, t.fix).text || t.detail}</p><dl><dt>Fix</dt><dd>${t.fix}</dd>${re ? html`<dt>Cause</dt><dd><button type="button" class="link" data-act="ticket" data-v="gtm:${re.cause}">GTM ${re.cause}, ${D.releases.find(r => r.version === re.cause).name}</button></dd>` : ""}
      ${book.length ? html`<dt>Orders</dt><dd><a href="#revenue">Off on ${book.map(r => r.day).join(", ")}</a></dd>` : ""}${t.accepted ? html`<dt>Accepted</dt><dd>${t.accepted.reason} Until ${t.accepted.until}.</dd>` : ""}</dl></div>
      <section><h2>History</h2><ul class="list">${t.history.map(h => html`<li><span class="muted">${h.when}</span><br>${cap1(h.what)}</li>`)}</ul></section>`;
  }
  function releaseSide(r) {
    const prev = r.version - 1, d = T.diff(D.containers[prev], D.containers[r.version]), hit = D.nights.find(n => n.cause === r.version);
    return html`<header><h1>GTM ${r.version}</h1></header><div class="meta-line">${r.name}<br>${r.by}, ${r.when}</div>${hit ? html`<p class="crit">Brought back an issue on ${hit.night}.</p>` : ""}
      <p><a class="btn small" href="#container?base=${prev}&from=${r.version}">Preview against GTM ${prev}</a></p>
      <section><h2>Changes</h2><ul class="list">${d.map(c => html`<li>${c.change === "changed" ? `${c.name}, ${c.field}: ${c.from || "nothing"} → ${c.to || "nothing"}` : `${c.name}: ${c.kind} ${c.change}`}</li>`)}</ul></section>`;
  }

  /* ---------------------------------------------------------------- settings */
  const A = D.admin;
  const TABS = {
    plan: ["Tracking plan", () => html`<div class="scroll"><table><thead><tr><th>Event</th><th>Pages</th><th>Parameters</th><th>Once per</th></tr></thead><tbody>${Object.entries(D.plan.events).map(([k, e]) => html`<tr><td><code>${k}</code></td><td>${e.steps.join(", ")}</td><td>${Object.entries(e.params).map(([p, t]) => html`<div><code>${p}</code> <span class="muted">${t}</span></div>`)}</td><td>${e.once_per || ""}</td></tr>`)}</tbody></table></div>
      <h3>Never sent</h3><p><code>${D.plan.pii_param_names.join(", ")}</code></p>`],
    schedule: ["Schedule", () => html`<table style="max-width:560px"><tbody>${[["Nightly audit", String(A.settings.audit_hour).padStart(2, "0") + ":00 UTC"], ["Reconciliation", String(A.settings.recon_hour).padStart(2, "0") + ":00 UTC"], ["Flag a gap above", Math.round(100 * A.settings.recon_tolerance) + "%"], ["Alerts go to", A.settings.alert_channel], ["Ticket project", A.settings.ticket_project]].map(([k, v]) => html`<tr><td>${k}</td><td class="num">${v}</td></tr>`)}</tbody></table>`],
    access: ["Access", () => html`<div class="scroll"><table style="max-width:820px"><thead><tr><th>Permission</th>${A.roles.roles.map(r => html`<th>${r}</th>`)}</tr></thead><tbody>${Object.entries(A.roles.actions).map(([k, v]) => html`<tr><td><code>${k}</code></td>${v.map(x => html`<td>${x ? "Yes" : html`<span class="muted">No</span>`}</td>`)}</tr>`)}</tbody></table></div>
      <h3>People</h3><table style="max-width:420px"><tbody>${Object.values(A.users).map(u => html`<tr><td>${u.name}</td><td>${u.role}</td></tr>`)}</tbody></table>`],
    integrations: ["Integrations", () => html`<div class="scroll"><table><thead><tr><th>Service</th><th>State</th><th class="num">Calls</th><th>Credentials</th></tr></thead><tbody>${A.integrations.map(i => html`<tr><td>${i.name}</td><td>${i.mode === "mock" ? "Mock" : i.mode}</td><td class="num">${i.calls}</td><td><code>${i.env.join(", ")}</code></td></tr>`)}</tbody></table></div>`],
    jobs: ["Jobs", () => html`<div class="scroll"><table><thead><tr><th class="num">Job</th><th>Kind</th><th>For</th><th>Queued</th><th>State</th><th class="num">Attempts</th><th>First error</th></tr></thead><tbody>${A.jobs.slice().reverse().map(j => html`<tr><td class="num">${j.id}</td><td><code>${j.kind}</code></td><td class="what">${j.what}</td><td class="nowrap">${j.at}</td><td>${j.status}</td><td class="num">${j.attempts}</td><td>${j.error || ""}</td></tr>`)}</tbody></table></div>`],
    audit: ["Audit log", () => html`<p>${A.verify.ok ? html`<span class="good">Hash chain intact</span>` : html`<span class="crit">Hash chain broken at entry ${A.verify.broken_at}</span>`}</p><div class="scroll"><table><thead><tr><th>Time</th><th>Who</th><th>Action</th><th>Target</th><th>Detail</th><th>Hash</th></tr></thead><tbody>${A.audit.map(e => html`<tr><td class="nowrap">${e.at}</td><td class="nowrap">${e.actor}</td><td><code class="${e.action === "refused" ? "crit" : ""}">${e.action}</code></td><td>${e.target}</td><td>${Object.entries(e.detail || {}).filter(x => x[1] !== null).map(([k, v]) => `${k}: ${show(v)}`).join(", ")}</td><td><code class="muted">${e.hash}</code></td></tr>`)}</tbody></table></div>`],
    logs: ["Logs", () => html`<pre>${A.logs.map(l => JSON.stringify(l)).join("\n")}</pre>`]
  };
  const settingsView = () => html`<h1 class="skip">Settings</h1><div class="sub-nav">${Object.entries(TABS).map(([k, t]) => html`<a href="#settings/${k}" ${k === tab ? html`aria-current="page"` : ""}>${t[0]}</a>`)}</div><div class="page">${TABS[tab][1]()}</div>`;

  /* ---------------------------------------------------------------- drawing and events */
  const DRAW = { session: sessionView, consent: consentView, container: containerView, revenue: revenueView, monitor: monitorView, settings: settingsView };
  function render() {
    const a = document.activeElement, key = a && a.dataset ? a.dataset.k : null, sel = a && a.type === "search" ? a.selectionStart : null, scroll = {};
    app.querySelectorAll("[data-scroll]").forEach(e => { scroll[e.dataset.scroll] = e.scrollTop; });
    app.innerHTML = put(DRAW[view]());
    tapeEl.innerHTML = put(tape());
    app.querySelectorAll("[data-scroll]").forEach(e => { if (render.view === view && scroll[e.dataset.scroll] && !(e.dataset.scroll === "side" && render.pick !== S.pick)) e.scrollTop = scroll[e.dataset.scroll]; });
    render.view = view; render.pick = S.pick;
    document.getElementById("nav").innerHTML = put(VIEWS.map(v => html`<a href="#${v}" ${v === view ? html`aria-current="page"` : ""}>${NAMES[v]}</a>`));
    document.title = `${NAMES[view]} · Tally`;
    if (key) { const e = [...document.querySelectorAll("[data-k]")].find(x => x.dataset.k === key); if (e) { e.focus({ preventScroll: true }); if (sel !== null) e.setSelectionRange(sel, sel); } }
    write();
  }
  const ACT = {
    list: v => { S.list = v; }, channel: v => { S.channel = v; }, clear: () => { S.q = ""; S.channel = "all"; S.issues = false; },
    pick: v => { S.pick = v; S.open = true; }, close: () => { S.open = false; }, copy: v => { copyText(v); return false; },
    copyIssues: () => { copyText(issues().map(f => `- [ ] **${sevWord[f.severity]}** ${cap1(f.title)} (${f.step})\n  ${f.fix}${f.ticket ? ` ${f.ticket.key}` : ""}`).join("\n")); return false; },
    effect: () => { document.getElementById("effect").scrollIntoView(); return false; },
    cell: v => { S.cell = v; S.open = true; },
    edit: v => edit(JSON.parse(v)),
    fixall: () => { for (let i = 0; i < 40; i++) { const d = T.apply(start(), S.edits), f = T.lint(d, D.sessions[shopOf(base())]["EEA/accept"], D.plan).map(g => fixesFor(g, d)).find(Boolean); if (!f) break; edit(f[1]); } },
    undo: () => { S.redo.push(S.edits[S.edits.length - 1]); S.edits = S.edits.slice(0, -1); }, redo: () => { S.edits = S.edits.concat(S.redo.pop()); },
    download: () => { save("container.json", JSON.stringify(T.apply(start(), S.edits), null, 2), "application/json"); return false; },
    tool: v => { S.tool = v; S.cause = null; S.shown = 50; }, day: v => { const i = Number(v), only = S.days.filter(Boolean).length === 1 && S.days[i], all = S.days.every(Boolean); S.days = only ? S.days.map(() => true) : all ? S.days.map((_, j) => j === i) : S.days.map((d, j) => j === i ? !d : d); S.shown = 50; },
    cause: v => { S.cause = S.cause === v ? null : v; S.shown = 50; }, more: () => { S.shown += 200; },
    csv: () => { const c = col(); save("orders.csv", [["order", "time", "region", "consent", "value", "refunded", "counted", "difference", "causes"], ...filtered().map(o => [o[0], clock(o[1]), D.regions[Object.keys(D.regions)[o[3]]], D.choices[o[4]], (o[2] / 100).toFixed(2), o[5] ? "yes" : "no", o[c], (Object.values(o[c + 1]).reduce((a, x) => a + x, 0) / 100).toFixed(2), Object.keys(o[c + 1]).join(" + ")])].map(r => r.map(csvCell).join(",")).join("\n") + "\n", "text/csv"); return false; },
    refunds: () => { save("refunds.ndjson", filtered().flatMap(o => o[10].map(tx => JSON.stringify({ client_id: o[11], events: [{ name: "refund", params: { transaction_id: tx, currency: D.plan.currency, value: o[2] / 100 } }] }) + "\n")).join(""), "application/x-ndjson"); return false; },
    ticket: v => { S.ticket = v; if (view !== "monitor") location.hash = "#monitor"; }, openNight: v => {
      S.night = Number(v); S.pick = S.cell = null; S.base = D.nights[v].version; S.from = S.file = null; S.edits = []; S.redo = [];
      if (view === "monitor" || view === "settings") { location.hash = "#session?night=" + v; return false; }
    }
  };
  const ON = {
    region: e => { const c = S.visitor.split("/")[1]; S.visitor = `${e.value}/${own(D.mix[e.value], c) ? c : "accept"}`; S.pick = null; }, choice: e => { S.visitor = S.visitor.split("/")[0] + "/" + e.value; S.pick = null; },
    policy: e => { S.policy[e.dataset.r] = e.value; }, base: e => { S.base = Number(e.value); if (S.from === S.base) S.from = null; S.edits = []; S.redo = []; }, from: e => { S.file = e.value === "file" ? S.file : null; S.from = Number(e.value) || null; S.edits = []; S.redo = []; },
    listen: e => edit([{ do: "listen", trigger: e.dataset.t, event: e.value }]), gpc: e => edit([{ do: "gpc", on: e.checked }]),
    default: e => { const d = Object.assign({}, T.defaults(T.apply(start(), S.edits).containerVersion, e.dataset.r, false), { [e.dataset.s]: e.value }); edit([Object.assign({ do: "default", region: e.dataset.r }, d)]); },
    file: e => { openFile(e.files[0]); return false; }
  };
  async function openFile(f) {
    if (!f) return;
    try {
      if (f.size > 5e6) throw new Error("That file is larger than 5 MB.");
      let c;
      try { c = JSON.parse(await f.text()); const cv = c.containerVersion; ["tag", "trigger", "variable"].forEach(k => { cv[k] = cv[k] || []; if (!Array.isArray(cv[k])) throw 0; });
        const s = D.sessions[shopOf(base())]; T.preview(D.containers[base()], c, s, D.plan, D.server, S.policy, D.mix); if (![...cv.tag, ...cv.trigger].every(t => typeof t.name === "string")) throw 0; } catch (e) { throw new Error("That is not a GTM container export."); }
      S.file = { name: f.name, container: c }; S.from = null; S.edits = []; S.redo = []; render();
    } catch (e) { say(e.message); }
  }
  document.addEventListener("click", ev => {
    const menu = document.querySelector(".menu[open]");
    if (menu && !menu.contains(ev.target)) menu.open = false;
    const el = ev.target.closest("[data-act]");
    if (!el || !(app.contains(el) || tapeEl.contains(el)) || el.disabled || (ev.target.closest("a") && !ev.target.closest("a[data-act]"))) return;
    if (el.dataset.act === "open") return;
    if (el.tagName === "A") ev.preventDefault();
    if (ACT[el.dataset.act](el.dataset.v) !== false) render();
  });
  document.addEventListener("change", ev => { const f = ON[ev.target.dataset.on]; if (f && f(ev.target) !== false) render(); });
  document.addEventListener("input", ev => { const k = ev.target.dataset.on; if (k === "q" || k === "oq") { S[k] = ev.target.value; S.shown = 50; render(); } });
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape") { const m = document.querySelector(".menu[open]"); if (m) m.open = false; else if (S.open) { S.open = false; render(); } return; }
    const b = ev.target;
    if (b.dataset && b.dataset.act === "open" && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); b.querySelector("input").click(); return; }
    if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && b.closest && b.closest("tr.ev")) {
      const all = [...app.querySelectorAll("tr.ev")], to = all[all.indexOf(b.closest("tr.ev")) + (ev.key === "ArrowDown" ? 1 : -1)];
      if (!to) return;
      ev.preventDefault();
      const next = to.querySelector("button");
      next.focus();
      ACT[to.dataset.act](to.dataset.v);
      if (innerWidth < 1024) S.open = false;
      render();
      const now = document.activeElement; if (now && now.scrollIntoView) now.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "/" && !/INPUT|SELECT/.test(b.tagName)) { const s = app.querySelector("input[type=search]"); if (s) { ev.preventDefault(); s.focus(); } }
    else if (view === "container" && (ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "z") { const k = ev.shiftKey ? "redo" : "undo"; if (S[ev.shiftKey ? "redo" : "edits"].length) { ev.preventDefault(); ACT[k](); render(); } }
  });
  const store = { get: () => { try { return localStorage.getItem("ta-theme"); } catch (e) { return null; } }, set: v => { try { localStorage.setItem("ta-theme", v); } catch (e) { /* private mode */ } } };
  const paint = () => { document.documentElement.dataset.theme = store.get() || "dark"; };
  document.getElementById("theme").addEventListener("click", () => { store.set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); paint(); });
  addEventListener("hashchange", () => { S.open = false; read(); render(); if (location.hash !== "#app") scrollTo(0, 0); reveal(); });
  /* a linked issue starts in view */
  function reveal() { const row = S.open && app.querySelector("tr.on"); if (row) row.scrollIntoView({ block: "center" }); }
  paint(); read(); render(); reveal();
})();
