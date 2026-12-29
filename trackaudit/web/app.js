(function () {
  "use strict";
  const T = globalThis.Tally, H = globalThis.TallyHar, D = JSON.parse(document.getElementById("data").textContent);
  const app = document.getElementById("app");

  /* ---------------------------------------------------------------- small tools */
  class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
  const esc = s => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const put = v => v instanceof Safe ? v.s : Array.isArray(v) ? v.map(put).join("") : v === false || v === null || v === undefined ? "" : esc(v);
  /* every value placed in a template is escaped unless it is itself a template */
  const html = (parts, ...vals) => new Safe(parts.reduce((a, p, i) => a + put(vals[i - 1]) + p));
  const euro = (c, digits) => (c < 0 ? "−" : "") + "€" + (Math.abs(c) / 100).toLocaleString("en-GB", { minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0 });
  const signed = c => (c > 0 ? "+" : "") + euro(c);
  const many = (n, one, more) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : more || one + "s"}`;
  const caches = [], memo = f => { const m = new Map(); caches.push(m); return (...a) => { const k = a.join("|"); if (!m.has(k)) m.set(k, f(...a)); return m.get(k); }; };
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const say = t => { const el = document.getElementById("say"); el.textContent = t; clearTimeout(say.t); say.t = setTimeout(() => { el.textContent = ""; }, 2600); };
  const SEV = ["critical", "high", "medium", "low"], sevWord = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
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
  const S = { night: D.nights.length - 1, visitor: "EEA/accept", list: "events", channel: "all", issues: false, q: "", pick: null, policy: Object.assign({}, D.policy), cell: null,
    base: null, from: null, edits: [], redo: [], file: null, tool: "ga4", days: D.days.map(() => true), cause: null, oq: "", shown: 50, ticket: null, status: "all", metric: "health", open: false, har: null, lost: false, dialog: false, harError: "",
    user: "ines", mode: "edit", change: null, title: "", note: "", plan: null, event: null, visit: null, planVersion: D.planVersion, planLog: [], accept: false };
  const VIEWS = ["overview", "session", "consent", "container", "revenue", "monitor", "settings"];
  const NAMES = { overview: "Overview", session: "Event flow", consent: "Consent", container: "Container", revenue: "Revenue", monitor: "Tickets", settings: "Settings" };
  const NAV = [["overview", "layout-dashboard"], ["session", "workflow"], ["consent", "cookie"], ["container", "boxes"], ["revenue", "wallet"], ["monitor", "list-checks"]];
  /* addresses from before the redesign */
  const OLD = { timeline: "session", funnel: "session", findings: "session?list=issues", checklist: "session?list=issues", meta: "session?channel=meta", gtm: "container?base=40",
    compare: "monitor", monitoring: "monitor", admin: "settings/jobs", plan: "settings/plan" };
  let view = "overview", tab = "plan";
  const versions = Object.keys(D.containers).map(Number);

  function read() {
    let h = location.hash.slice(1);
    try { h = decodeURIComponent(h); } catch (e) { h = ""; }
    const old = /^finding\/([A-Z]-\d+)$/.exec(h);
    if (old) { S.night = 0; S.visitor = "EEA/accept"; h = old[1][0] === "G" ? "container?base=40" : `session?issue=${old[1]}`; history.replaceState(null, "", "#" + h); }
    else if (own(OLD, h)) { h = OLD[h]; history.replaceState(null, "", "#" + h); }
    const [path, query] = h.split(/\?(.*)/s), [v, sub] = path.split("/"), q = new URLSearchParams(query || "");
    view = VIEWS.includes(v) ? v : "overview";
    tab = own(TABS, sub || "") ? sub : "plan";
    const night = q.has("issue") && !q.has("night") ? 0 : Number(q.get("night"));
    if ((q.has("night") || q.has("issue")) && D.nights[night]) S.night = night;
    if (VISITORS.includes(q.get("visitor"))) S.visitor = q.get("visitor");
    if (view === "session") {
      if (q.get("from") === "sample") { if (!S.har || !S.har.sample) openRecording(D.sample, true); }
      else if (q.get("from") === "file") S.lost = !S.har || S.har.sample;
      else if (["night", "visitor", "issue"].some(k => q.has(k))) S.har = null;
      if (q.get("from") !== "file") S.lost = false;
      if (S.lost) S.har = null;
      if (q.has("list")) S.list = q.get("list") === "issues" ? "issues" : "events";
      if (["push", "ga4", "meta", "all"].includes(q.get("channel")) && !(S.har && q.get("channel") === "push")) S.channel = q.get("channel");
      if (q.has("q")) { S.q = q.get("q").slice(0, 80); S.list = "events"; S.pick = null; }
      if (q.has("issue")) { const f = issues().find(x => x.id === q.get("issue") || x.key === q.get("issue")); if (f) { S.pick = f.row || "issue:" + f.key; S.open = true; } }
    }
    if (view === "revenue") {
      if (["ga4", "meta"].includes(q.get("tool"))) S.tool = q.get("tool");
      if (q.has("cause")) { S.cause = own(LABEL[S.tool], q.get("cause")) ? q.get("cause") : null; S.shown = 50; }
      if (q.has("days")) { const on = D.days.map((_, i) => q.get("days").split(".").includes(String(i))); if (on.some(Boolean)) S.days = on; }
      if (q.has("order")) S.oq = q.get("order").slice(0, 80);
    }
    if (view === "container") {
      S.mode = q.get("view") === "changes" || q.has("change") ? "changes" : "edit";
      if (D.changes.some(c => c.id === q.get("change"))) { S.change = q.get("change"); if (S.mode === "changes") S.open = true; }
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
      if (S.har || S.lost) q.set("from", S.har && S.har.sample ? "sample" : "file");
      else { q.set("night", S.night); if (S.visitor !== "EEA/accept") q.set("visitor", S.visitor); }
      if (S.list === "issues") q.set("list", "issues");
      if (S.channel !== "all") q.set("channel", S.channel);
      if (S.q.trim()) q.set("q", S.q.trim());
    } else if (view === "revenue") {
      if (S.tool !== "ga4") q.set("tool", S.tool);
      if (S.cause) q.set("cause", S.cause);
      if (!S.days.every(Boolean)) q.set("days", S.days.map((on, i) => on ? i : "").filter(x => x !== "").join("."));
      if (S.oq.trim()) q.set("order", S.oq.trim());
    } else if (view === "container" && S.mode === "changes") {
      q.set("view", "changes");
      if (S.change) q.set("change", S.change);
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
  const hide = v => T.redact(v, D.plan);
  const VENDOR = { ga4: "GA4", meta: "Meta", push: "Data layer" };

  function findingsOf(shop, version, visitor) {
    const cap = run(shop, version, visitor), policy = S.policy[cap.region], j = T.judge(cap, policy), leaks = new Set(j.ga4.leaks.map(x => x.step + "|" + hide(x.event)));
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
    const rows = [], total = cap.steps.reduce((a, s) => a + s.end, 0), j = T.judge(cap, S.policy[cap.region]), lost = (v, s, e) => j[v].losses.some(x => x.step === s && x.event === e);
    let offset = 0;
    cap.steps.forEach(s => {
      rows.push({ id: "step:" + s.step, kind: "step", step: s.step, page: s.page, from: offset, to: offset + s.end });
      const at = t => offset + t, push = r => rows.push(Object.assign({ step: s.step, from: offset, to: offset + s.end, found: [] }, r));
      s.dataLayer.forEach((p, i) => {
        if (p.event) push({ id: `${s.step}:p${i}`, kind: "push", name: hide(p.event), at: at(s.times[i]), consent: s.consent[i], i, body: T.redact(p, D.plan) });
        s.hits.forEach((h, n) => { if (h.push === i) push({ id: `${s.step}:g${n}`, kind: "ga4", vendor: "ga4", name: hide(h.en), at: at(h.t), consent: h.consent, i, tag: h.tag, body: T.redact(Object.assign({ event: h.en }, h.params), D.plan) }); });
        s.pixel.forEach((x, n) => { if (x.push === i) push({ id: `${s.step}:m${n}`, kind: "meta", vendor: "meta", name: x.event_name, at: at(x.t), consent: x.consent, i, eventId: x.event_id, body: Object.assign({ event_id: x.event_id }, x.params) }); });
        s.blocked.forEach((b, n) => { if (b.push === i) push({ id: `${s.step}:b${n}`, kind: "held", vendor: b.vendor, name: b.event, at: at(s.times[i]), i, tag: b.tag, lost: lost(b.vendor, s.step, b.event) }); });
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
  /* a recording from another site: only what left the browser is known, not what the page pushed */
  function openRecording(har, sample) {
    const cap = H.read(har, D.plan), found = H.check(cap, D.plan).findings.map(f => Object.assign(f, { key: `${T.keyOf(f)}:${f.id}`, causes: [], area: D.areas[f.rule] }));
    S.har = Object.assign({ cap, found, sample }, recordedRows(cap, found));
    Object.assign(S, { list: "events", channel: "all", q: "", pick: null, open: false, dialog: false, harError: "", lost: false });
  }
  function recordedRows(cap, found) {
    const rows = [], EVERY = ["repeat_hit", "duplicate_event", "meta_consent", "meta_event_id", "blocked"];
    cap.steps.forEach((s, n) => {
      const from = s.start, to = s.start + s.end, row = (r, i, more) => Object.assign({ id: `${n}:${i}`, step: s.step, from, to, at: from + r.t, found: [] }, more);
      rows.push({ id: "step:" + n, kind: "step", step: s.step, page: hide(s.title), from, to });
      [...s.hits.map((h, i) => row(h, "g" + i, { kind: "ga4", vendor: "ga4", name: hide(h.en), consent: h.consent, ads: h.ads, tag: h.tid || "GA4", body: hide(Object.assign({ event: h.en }, h.params)) })),
        ...s.pixel.map((x, i) => row(x, "m" + i, { kind: "meta", vendor: "meta", name: hide(x.event_name), tag: x.id ? `Pixel ${x.id}` : "Meta pixel", eventId: x.event_id, body: hide(Object.assign({ event_id: x.event_id }, x.params)) })),
        ...s.blocked.map((b, i) => row(b, "b" + i, { kind: "held", vendor: b.vendor, name: hide(b.event), tag: VENDOR[b.vendor], blocked: true }))].sort((a, b) => a.at - b.at).forEach(r => rows.push(r));
    });
    found.forEach(f => {
      const meta = /^meta_/.test(f.rule) || (f.rule === "pii" && !cap.steps.some(s => s.step === f.step && s.hits.some(h => hide(h.en) === f.event)));
      const mine = rows.filter(r => r.found && r.step === f.step && r.name === f.event && r.kind === (f.rule === "blocked" ? "held" : meta ? "meta" : "ga4")), on = EVERY.includes(f.rule) ? mine : mine.slice(0, 1);
      on.forEach(r => r.found.push(f));
      f.row = on.length ? on[on.length - 1].id : null;
    });
    return { rows };
  }
  const model = () => { if (S.har) return S.har; const cap = session(), found = findingsOf(night().shop, night().version, S.visitor); return Object.assign({ cap, found }, rowsOf(cap, found)); };
  const issues = () => model().found;

  /* ---------------------------------------------------------------- the week */
  const FIRST = 2, WEEK = 168, along = h => (100 * Math.max(0, Math.min(h - FIRST, WEEK)) / WEEK).toFixed(2) + "%";

  /* ---------------------------------------------------------------- parts every page uses */
  const icon = n => html`<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const TONE = { critical: "bad", high: "high", medium: "warn", low: "" };
  const badge = (tone, l, i) => html`<span class="badge ${tone}">${i ? icon(i) : ""}${l}</span>`;
  const sev = s => badge(TONE[s], sevWord[s]);
  const chip = (i, l, n) => html`<h2 class="chip"><span class="ico">${icon(i)}</span><span>${l}${n === undefined ? "" : html` <span class="n">${n}</span>`}</span></h2>`;
  const head = (title, sub, actions) => html`<header class="head"><div class="grow"><h1>${title}</h1><p>${sub}</p></div>${actions || ""}</header>`;
  const seg = (key, now, items, label) => html`<div class="seg" role="group" aria-label="${label}">${items.map(([v, l, extra]) => html`<button type="button" data-act="${key}" data-v="${v}" aria-pressed="${String(v === now)}" data-k="${key}-${v}">${l}${extra || ""}</button>`)}</div>`;
  const closer = html`<button type="button" class="tool closer" data-act="close" data-k="closer" aria-label="Close details">${icon("x")}</button>`;
  const PAGE = { home: ["Home", "house"], product: ["Product", "package"], cart: ["Cart", "shopping-cart"], checkout: ["Checkout", "credit-card"], purchase: ["Thank you", "circle-check-big"] };
  const pageName = s => own(PAGE, s) ? PAGE[s][0] : cap1(s), pageIcon = s => own(PAGE, s) ? PAGE[s][1] : "globe";
  const took = ms => ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
  const cap1 = s => s.charAt(0).toUpperCase() + s.slice(1);
  const shortNight = n => n.split(" ").slice(0, 2).join(" ");
  const nightSeg = () => seg("openNight", String(S.night), D.nights.map((n, i) => [String(i), shortNight(n.night), n.cause ? html`<i class="dot bad"></i>` : ""]), "Audit");
  const ring = v => html`<svg class="ring" viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="18"/><circle class="v ${v < 50 ? "bad" : v < 80 ? "warn" : ""}" cx="22" cy="22" r="18" pathLength="100" stroke-dasharray="${Math.max(0, v - 4)} 100"/></svg>`;

  /* a smooth line through the points that never overshoots them */
  function curve(p) {
    const n = p.length, d = [], m = [];
    for (let i = 0; i < n - 1; i++) d.push((p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0]));
    for (let i = 0; i < n; i++) m.push(i === 0 ? d[0] : i === n - 1 ? d[n - 2] : d[i - 1] * d[i] <= 0 ? 0 : 2 / (1 / d[i - 1] + 1 / d[i]));
    return p.map((q, i) => { if (!i) return `M${q[0]} ${q[1].toFixed(1)}`; const a = p[i - 1], h = (q[0] - a[0]) / 3; return `C${(a[0] + h).toFixed(1)} ${(a[1] + m[i - 1] * h).toFixed(1)} ${(q[0] - h).toFixed(1)} ${(q[1] - m[i] * h).toFixed(1)} ${q[0]} ${q[1].toFixed(1)}`; }).join("");
  }

  /* ---------------------------------------------------------------- overview */
  const seenOf = memo((shop, version, draft) => { const c = draft ? T.apply(D.containers[version], JSON.parse(draft)) : D.containers[version];
    return Math.round(100 * VISITORS.filter(v => T.simulate(c, D.sessions[shop][v]).steps.some(s => s.hits.some(h => h.en === "purchase"))).reduce((a, v) => { const [r, k] = v.split("/"); return a + D.mix[r][k]; }, 0)); });
  const gapOf = i => { const b = books(D.orders.filter(o => dayOf(o) === i), 6); return b.net ? Math.round(100 * (b.reported / b.net - 1)) : 0; };
  const plus = (n, u) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n) + (u || "");
  const METRICS = {
    health: ["Tracking health", D.nights.map(n => n.health), v => String(v), [0, 100], v => v, "shield-check"],
    issues: ["Open issues", D.nights.map(n => SEV.reduce((a, s) => a + n.counts[s], 0)), v => String(v), [0, 12], v => -v, "triangle-alert"],
    seen: ["Orders GA4 sees", null, v => v + "%", [0, 100], v => v, "shopping-cart"],
    gap: ["GA4 revenue against the shop", null, v => plus(v, "%"), [-40, 100], v => -Math.abs(v), "wallet"]
  };
  function overviewView() {
    if (!METRICS.seen[1]) { METRICS.seen[1] = D.nights.map(n => seenOf(n.shop, n.version, "")); METRICS.gap[1] = D.nights.map((_, i) => gapOf(i)); }
    const [label, vals, fmt, [lo, hi]] = METRICS[S.metric], n = vals.length, end = D.nights[n - 1], X = i => 50 + i * 100, Y = v => 200 - 190 * (v - lo) / (hi - lo), pts = vals.map((v, i) => [X(i), Y(v)]), line = curve(pts);
    const ticks = [0, 1, 2, 3, 4].map(i => lo + (hi - lo) * i / 4), at = r => (100 * (X((r.at - FIRST) / 24)) / 700).toFixed(2) + "%";
    const tile = k => { const [l, v, f, , good] = METRICS[k], d = v[n - 1] - v[0], up = good(v[n - 1]) - good(v[0]); return html`<button type="button" class="tile" data-act="metric" data-v="${k}" data-k="metric-${k}" aria-pressed="${String(k === S.metric)}"><span class="label">${l}</span><span class="row"><b class="value">${f(v[n - 1])}</b>${d ? badge(up > 0 ? "good" : up < 0 ? "bad" : "", plus(d, k === "gap" ? " pts" : k === "seen" ? " pts" : ""), d > 0 ? "arrow-up-right" : "arrow-down-right") : ""}</span></button>`; };
    const open = D.changes.filter(c => c.status === "review").pop(), edits = open ? open.edits || [] : recover(end.version), p = T.preview(D.containers[end.version], T.apply(D.containers[end.version], edits), D.sessions[end.shop], D.plan, D.server, S.policy, D.mix), more = Math.round(p.after.purchases_per_100 - p.before.purchases_per_100);
    const found = findingsOf(end.shop, end.version, "EEA/accept"), names = Object.keys(D.plan.events), dup = D.orders.filter(o => o[10].length), lint = lintOf(end.shop, end.version);
    const todo = [
      ...D.tickets.filter(t => t.status === "open").map(t => ["triangle-alert", TONE[t.severity], cap1(t.title), `${t.key}, ${pageName(t.step || t.fp.split(":")[1]).toLowerCase()} page`, html`<button type="button" class="btn sm" data-act="ticket" data-v="${t.fp}">Open ticket</button>`]),
      ...(dup.length ? [["receipt-text", "warn", `${euro(dup.reduce((a, o) => a + (o[7].duplicate || 0), 0))} counted twice in GA4`, `${many(dup.length, "order")} can be refunded in GA4`, html`<a class="btn sm" href="#revenue?cause=duplicate">Review</a>`]] : []),
      ...(lint.length ? [["boxes", TONE[lint[0].severity], `${many(lint.length, "problem")} in GTM ${end.version}`, cap1(lint[0].title), html`<a class="btn sm" href="#container?base=${end.version}">Fix</a>`]] : []),
      ...D.tickets.filter(t => t.status === "accepted").map(t => ["clock", "", cap1(t.title), `Accepted until ${t.accepted.until}`, html`<button type="button" class="btn sm" data-act="ticket" data-v="${t.fp}">Review</button>`])];
    return html`${head("Overview", `${D.site}, ${D.nights[0].night} to ${end.night}`, html`${opener("Audit your own site")}<a class="btn primary" href="#session?night=${n - 1}">${icon("workflow")}Open the latest audit</a>`)}${dialog()}
      <section class="card trend"><div class="plot"><div class="plot-head"><div><div class="muted">${label}</div><div class="value big">${fmt(vals[n - 1])}</div></div><span class="legend">${icon("rocket")}GTM release</span></div>
        <div class="chart" role="group" aria-label="${label} by night">
          <div class="area">${ticks.map(t => html`<span class="tick" style="top:${(100 * Y(t) / 220).toFixed(2)}%">${fmt(Math.round(t))}</span>`)}<svg viewBox="0 0 700 220" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="fill" x1="0" x2="0" y1="0" y2="1"><stop stop-color="var(--acc)" stop-opacity=".3"/><stop offset="1" stop-color="var(--acc)" stop-opacity="0"/></linearGradient></defs>
            ${ticks.map(t => html`<path class="gridline" d="M0 ${Y(t).toFixed(1)}H700"/>`)}<path d="${line}V200H50Z" fill="url(#fill)"/><path class="line" d="${line}"/></svg>
          ${D.releases.map(r => html`<button type="button" class="flag ${D.nights.some(x => x.cause === r.version) ? "bad" : ""}" style="left:${at(r)}" data-act="ticket" data-v="gtm:${r.version}" aria-label="GTM ${r.version}, ${r.name}">${r.version}</button>`)}
          ${vals.map((v, i) => html`<button type="button" class="pt ${i === n - 1 ? "on" : ""}" style="left:${(100 * X(i) / 700).toFixed(2)}%;--y:${(100 * Y(v) / 220).toFixed(2)}%" data-act="openNight" data-v="${i}" aria-label="${D.nights[i].night}, ${fmt(v)}"><i></i><b>${fmt(v)}</b></button>`)}</div>
          <div class="days">${D.nights.map(x => html`<span>${shortNight(x.night)}</span>`)}</div></div></div>
        <div class="tiles">${Object.keys(METRICS).map(tile)}</div></section>
      <div class="grid g-side"><section class="card flush"><div class="card-head">${chip("list-checks", "Needs you", todo.length)}</div><div class="list">${todo.length ? todo.map(([i, tone, a, b, btn]) => html`<div><span class="disc ${tone}">${icon(i)}</span><div class="grow"><b>${a}</b><div class="small muted">${b}</div></div>${btn}</div>`) : html`<p class="empty">All quiet.</p>`}</div></section>
      <section class="card hero"><span class="badge">${open ? "Waits for approval" : p.safe ? "Safe to publish" : "Needs a look"}</span><h2>${open ? open.title : "Regional consent defaults"}</h2><p class="huge num">${plus(more)}</p><p>orders GA4 would see in every 100</p><a class="btn" href="${open ? `#container?change=${open.id}` : `#container?base=${end.version}&edits=${encodeURIComponent(JSON.stringify(edits))}`}">${open ? "Review the change" : "Preview the change"}${icon("arrow-right")}</a></section></div>
      <section class="card flush"><div class="card-head">${chip("route", "Planned events", names.length)}<span class="small muted">${end.night}</span></div><div class="funnel">${run(end.shop, end.version, "EEA/accept").steps.map(s => { const mine = names.filter(e => D.plan.events[e].steps.includes(s.step)); return html`<div><div class="page"><span class="disc">${icon(pageIcon(s.step))}</span><b>${pageName(s.step)}</b></div>${mine.map(e => { const f = found.find(x => x.step === s.step && x.event === e); return html`<a class="evt ${f ? TONE[f.severity] : "ok"}" href="#session?night=${n - 1}&${f ? "issue=" + encodeURIComponent(f.key) : "q=" + e}">${icon(f ? "x" : "check")}<span>${e}${f ? html`<small>${short(f)}</small>` : ""}</span></a>`; })}</div>`; })}</div></section>`;
  }

  /* ---------------------------------------------------------------- event flow */
  const visitorSelects = () => { const [r, c] = S.visitor.split("/"); return html`<label class="opt"><span>Visitor</span><select class="field" data-on="region" data-k="region" aria-label="Region">${Object.keys(D.mix).map(k => html`<option value="${k}" ${k === r ? "selected" : ""}>${D.regions[k]}</option>`)}</select></label>
    <label class="opt"><span>Consent</span><select class="field" data-on="choice" data-k="choice" aria-label="Consent choice">${Object.keys(D.mix[r]).map(k => html`<option value="${k}" ${k === c ? "selected" : ""}>${D.choices[k]}</option>`)}</select></label>`; };

  /* one line per path: what the site did, the tag that reacted, what the vendor received */
  function linesOf(rows) {
    const out = [];
    rows.forEach(r => {
      if (r.kind === "step") return out.push({ step: r });
      if (r.kind === "push") {
        const kids = rows.filter(k => k.step === r.step && k.i === r.i && k.vendor === "ga4");
        return kids.length ? kids.forEach((k, n) => out.push({ src: r, hit: k, branch: n > 0, more: n < kids.length - 1 })) : out.push({ src: r });
      }
      if (r.kind === "none") out.push({ src: r }); else if (r.vendor === "meta" || r.i === undefined) out.push({ hit: r });
    });
    out.forEach(l => { if (l.step) return; l.id = (l.src && (!l.hit || !l.hit.found.length) && l.src.found.length ? l.src : l.hit || l.src).id; l.found = [...new Set([...(l.hit ? l.hit.found : []), ...(l.src ? l.src.found : [])])].sort((a, b) => SEV.indexOf(a.severity) - SEV.indexOf(b.severity)); });
    return out;
  }
  function endOf(l) {
    if (l.found.length) return html`${badge(TONE[l.found[0].severity], short(l.found[0]), "x")}${l.found.length > 1 ? html`<span class="small muted">+${l.found.length - 1}</span>` : ""}`;
    if (l.hit && l.hit.blocked) return badge("", "Blocked", "ban");
    if (l.hit && l.hit.kind === "held") return l.hit.lost ? badge("warn", "Held, though allowed", "ban") : badge("", "Held, no consent", "ban");
    if (l.hit && S.har && l.hit.consent === "denied") return badge("", "Cookieless ping", "cookie");
    if (l.hit) return badge("good", `${VENDOR[l.hit.kind]} received`, "check");
    return own(D.plan.events, l.src.name) && l.src.name !== "page_view" ? badge("warn", "No tag fired", "x") : html`<span class="small muted">No tag needed</span>`;
  }
  const opener = (label, primary) => html`<button type="button" class="btn ${primary ? "primary" : ""}" data-act="audit" data-k="audit">${icon("scan-search")}${label}</button>`;
  function sessionView() {
    if (S.lost) return html`${head("Event flow", "Recording closed")}<div class="card empty tall">${icon("file-up")}<b>Open the file again</b><span>A recording isn't stored, so a reload closes it.</span><div class="acts">${opener("Open a recording", true)}<a class="btn" href="#session?night=${D.nights.length - 1}">Back to the demo</a></div></div>${dialog()}`;
    const m = model(), counts = T.countOf(m.found), of = k => m.rows.filter(r => r.kind === k).length, q = S.q.trim().toLowerCase();
    const has = r => r && (r.name.toLowerCase().includes(q) || (r.tag || "").toLowerCase().includes(q) || JSON.stringify(r.body || "").toLowerCase().includes(q));
    let lines = linesOf(m.rows).filter(l => l.step || ((S.channel === "all" || (S.channel === "push" ? l.src : l.hit && l.hit.vendor === S.channel)) && (!q || has(l.src) || has(l.hit))));
    lines = lines.filter((l, i) => !l.step || (lines[i + 1] && !lines[i + 1].step));
    if (!S.pick || !(m.rows.some(r => r.id === S.pick) || m.found.some(f => "issue:" + f.key === S.pick))) S.pick = (m.found.find(f => f.row) || {}).row || (m.rows[1] || {}).id;
    const h = T.health(counts);
    return html`${S.har ? head("Event flow", `${S.har.cap.site}, ${many(S.har.cap.steps.length, "page")}${S.har.sample ? ", sample visit" : ""}`, html`${opener("Open another")}<a class="btn" href="#session?night=${D.nights.length - 1}" data-k="leave">${icon("x")}Close recording</a>`)
      : head("Event flow", `GTM ${night().version} on ${night().night}`, html`${nightSeg()}${opener("Audit your own site")}`)}
      <section class="card stats"><div class="stat">${ring(h)}<div><span class="label">Health</span><b>${h}</b></div></div><div class="stat"><div><span class="label">Issues</span><span class="sevs">${m.found.length ? SEV.filter(s => counts[s]).map(s => badge(TONE[s], `${counts[s]} ${s}`)) : badge("good", "None", "check")}</span></div></div>
        <div class="stat"><div><span class="label">GA4 hits</span><b>${of("ga4")}</b></div></div><div class="stat"><div><span class="label">Meta events</span><b>${of("meta")}</b></div></div><div class="stat"><div><span class="label">${S.har ? "Blocked" : "Held back"}</span><b>${of("held")}</b></div></div></section>
      <div class="toolbar">${S.har ? "" : html`${visitorSelects()}<span class="push"></span>`}${seg("list", S.list, [["events", "Flow"], ["issues", `Issues ${m.found.length}`]], "Show")}
      ${S.list === "events" ? html`${seg("channel", S.channel, [["all", "All"], ["push", "Data layer"], ["ga4", "GA4"], ["meta", "Meta"]].filter(x => !S.har || x[0] !== "push"), "Channel")}
      <span class="search">${icon("search")}<input class="field" type="search" data-on="q" data-k="q" value="${S.q}" placeholder="Event or value" aria-label="Search events"></span>` : html`<button type="button" class="btn" data-act="copyIssues">${icon("copy")}Copy as Markdown</button>`}</div>
      <div class="split ${S.open ? "open" : ""}"><div class="pane">${S.list === "issues" ? issueTable(m.found) : flowTable(lines, m)}</div>${panel(inspector(m))}</div>${dialog()}`;
  }
  const dialog = () => !S.dialog ? "" : html`<dialog class="dlg" aria-labelledby="dlg-t"><header><span class="disc">${icon("scan-search")}</span><div class="grow"><h2 id="dlg-t">Audit your own site</h2><div class="small muted">The file stays in this browser.</div></div><button type="button" class="tool" data-act="shut" aria-label="Close">${icon("x")}</button></header>
    <label class="drop" tabindex="0" role="button" data-act="open" data-k="drop">${icon("file-up")}<b>Choose a HAR file</b><small>or drop it here</small><input type="file" accept=".har,.json,application/json" data-on="har" hidden></label>
    ${S.harError ? html`<div class="well crit" role="alert">${S.harError}</div>` : ""}
    <ol class="how"><li><b>Open DevTools, Network</b><span>Tick Preserve log.</span></li><li><b>Buy something</b><span>Answer the banner and go through to the thank-you page.</span></li><li><b>Export HAR</b><span>The download arrow above the request list.</span></li></ol>
    <button type="button" class="btn wide" data-act="sample">Try a sample visit</button></dialog>`;
  const panel = body => html`<button type="button" class="shade" data-act="close" tabindex="-1" aria-hidden="true"></button><aside class="card side" data-scroll="side" aria-label="Details">${body}</aside>`;
  function flowTable(lines, m) {
    if (!lines.length) return html`<div class="card empty">${icon("search")}<b>No events match</b><button type="button" class="btn sm" data-act="clear">Clear the filters</button></div>`;
    const groups = [];
    lines.forEach(l => l.step ? groups.push({ step: l.step, lines: [] }) : groups[groups.length - 1].lines.push(l));
    return groups.map(({ step: s, lines: ls }) => {
      const span = s.to - s.from, mine = m.found.filter(f => f.step === s.step);
      return html`<section class="card flush lane"><div class="card-head"><span class="disc">${icon(pageIcon(s.step))}</span><h2>${pageName(s.step)}<small>${s.page}</small></h2>
        <span class="time" aria-hidden="true">${m.rows.filter(r => r.step === s.step && r.kind !== "step" && r.kind !== "none").map(r => html`<i class="${r.found.length ? TONE[r.found[0].severity] || "warn" : r.kind === "held" ? "off" : r.kind === "push" ? "src" : "ok"}" style="left:${(100 * (r.at - s.from) / (span || 1)).toFixed(1)}%"></i>`)}</span><span class="small muted num">${(span / 1000).toFixed(1)} s</span>
        ${mine.length ? badge(TONE[mine[0].severity], many(mine.length, "issue")) : badge("good", "Clean", "check")}</div>
        <table class="flow"><tbody>${ls.map(l => {
          const on = r => r && r.id === S.pick, tone = l.found.length ? TONE[l.found[0].severity] || "warn" : l.hit && l.hit.kind === "held" ? l.hit.lost ? "warn" : "off" : l.hit ? "ok" : "none", src = l.src, name = src ? src.name : l.hit.name;
          const from = src || l.hit, first = src ? src.found.length ? TONE[src.found[0].severity] || "warn" : tone === "none" ? "" : "ok" : tone;
          return html`<tr class="ev ${tone} ${on(src) || on(l.hit) ? "on" : ""}" data-act="pick" data-v="${l.id}">
            <td class="c-ev">${l.branch ? html`<span class="skip">${name}</span>` : html`<button type="button" class="node ${on(src) || (!src && on(l.hit)) ? "now" : ""}" data-act="pick" data-v="${from.id}" data-k="row-${from.id}" ${on(from) ? html`aria-current="true"` : ""}><span class="ico ${first}">${icon(from.kind === "none" ? "link-2-off" : src ? "braces" : "target")}</span><span><b>${name}</b><small>${from.kind === "none" ? "Never pushed" : took(from.at - from.from)}</small></span></button>`}</td>
            <td class="c-w"><i class="wire ${tone} ${l.branch ? "branch" : ""}"></i></td>
            <td class="c-tag">${l.hit ? html`<button type="button" class="node tag ${on(l.hit) ? "now" : ""}" data-act="pick" data-v="${l.hit.id}" data-k="${src ? "row-" + l.hit.id : "tag-" + l.hit.id}" ${src && on(l.hit) ? html`aria-current="true"` : ""}><span class="state ${tone}">${icon({ ok: "check", off: "pause" }[tone] || "x")}</span><span><b>${l.hit.tag || "Meta pixel"}</b></span></button>` : html`<span class="gap"></span>`}</td>
            <td class="c-w"><i class="wire ${tone}"></i></td><td class="c-end">${endOf(l)}</td></tr>`;
        })}</tbody></table></section>`;
    });
  }
  const SHORT = { consent_leak: "Sent before consent", pii: "Personal data", duplicate_event: "Sent twice", misnamed_event: "Wrong name", missing_event: "Never fires", missing_param: "Missing parameter", wrong_type: "Wrong type", item_incomplete: "Incomplete item",
    unplanned_param: "Not in the plan", event_name_format: "Invalid name", capi_dedup: "Counted twice", meta_consent: "Sent without consent", consent_signal: "No consent state", repeat_hit: "Sent twice", meta_event_id: "No event ID", value_mismatch: "Values differ", blocked: "Blocked" };
  const short = f => S.har && f.rule === "meta_consent" ? "No ad consent" : SHORT[f.rule] || f.title;
  function recordedIssues(found) {
    return html`<section class="card flush"><div class="card-head">${chip("triangle-alert", "Issues", found.length)}</div>${found.length ? html`<table><thead><tr><th>Issue</th><th>Severity</th><th class="hide-s">Area</th></tr></thead><tbody>${found.map(f => { const id = f.row || "issue:" + f.key; return html`<tr class="ev ${S.pick === id ? "on" : ""}" data-act="pick" data-v="${id}"><td><button type="button" class="link" data-act="pick" data-v="${id}" data-k="iss-${f.key}"><b>${cap1(f.title)}</b></button><span class="sub">${f.step}</span></td><td>${sev(f.severity)}</td><td class="hide-s">${f.area}</td></tr>`; })}</tbody></table>`
      : html`<div class="empty">${icon("circle-check-big")}<b>No issues in this visit</b></div>`}</section>`;
  }
  function issueTable(found) {
    if (S.har) return recordedIssues(found);
    const lint = lintOf(night().shop, night().version), latest = D.nights[D.nights.length - 1], later = new Set(findingsOf(latest.shop, latest.version, S.visitor).map(f => f.key));
    const row = f => { const id = f.row || "issue:" + f.key; return html`<tr class="ev ${S.pick === id ? "on" : ""}" data-act="pick" data-v="${id}"><td><button type="button" class="link" data-act="pick" data-v="${id}" data-k="iss-${f.key}"><b>${cap1(f.title)}</b></button><span class="sub">${pageName(f.step)}, ${f.area}${f.ticket ? `, ${f.ticket.key}` : ""}</span></td>
      <td>${sev(f.severity)}</td><td class="hide-s">${S.night === D.nights.length - 1 ? badge("accent", "Open") : later.has(f.key) ? badge("warn", "Still open") : badge("good", "Fixed", "check")}</td></tr>`; };
    return html`<section class="card flush"><div class="card-head">${chip("triangle-alert", "Issues", found.length)}<a class="end btn sm" href="#container?base=${night().version}">${many(lint.length, "problem")} in GTM ${night().version}</a></div>
      ${found.length ? html`<table><thead><tr><th>Issue</th><th>Severity</th><th class="hide-s">By ${latest.night}</th></tr></thead><tbody>${found.map(row)}</tbody></table>` : html`<div class="empty">${icon("circle-check-big")}<b>No issues for this visitor</b></div>`}</section>`;
  }

  function inspector(m) {
    const r = m.rows.find(x => x.id === S.pick), lone = m.found.find(f => "issue:" + f.key === S.pick), found = r ? r.found || [] : lone ? [lone] : [];
    const top = (i, name, sub) => html`<header><span class="disc">${icon(i)}</span><div class="grow"><h2>${name}</h2><div class="small muted">${sub}</div></div>${closer}</header>`;
    if (!r) return html`${top("triangle-alert", lone ? lone.event : "Nothing selected", lone ? pageName(lone.step) : "")}${found.map(finding)}`;
    const s = m.cap.steps.find(x => x.step === r.step), where = pageName(r.step).toLowerCase();
    return html`${top(r.kind === "none" ? "link-2-off" : r.kind === "push" ? "braces" : r.kind === "held" ? "ban" : r.vendor === "meta" ? "target" : "send", r.name, r.kind === "none" ? `Planned on the ${where} page` : `${r.kind === "held" ? "Held back from " + VENDOR[r.vendor] : VENDOR[r.kind]}, ${where} page`)}
      ${found.map(finding)}${r.kind === "none" || r.blocked ? "" : r.kind === "held" ? html`<div class="well">${r.tag || "The Meta pixel"} waited for ${r.vendor === "ga4" ? "analytics" : "ad"} consent. ${r.lost ? "This region's rule allowed the event." : "This visitor hadn't given it."}</div>` : payload(r)}${trace(r, s, m)}`;
  }
  /* a recorded explanation holds only for the fix it was written about */
  const wordsFor = (key, fix) => { const x = D.explanations[key]; return x && x.fix === fix ? x : {}; };
  function finding(f) {
    const x = wordsFor(f.key, f.fix);
    return html`<div class="finding ${TONE[f.severity]}">${sev(f.severity)}<h3>${cap1(f.title)}</h3><p>${x.text || f.detail}</p>
      <div class="fix"><span class="disc">${icon("wrench")}</span><p>${f.fix}</p></div>
      ${f.causes.length || f.ticket ? html`<div class="links">${f.causes.map(g => html`<a href="#container?base=${night().version}">${icon("boxes")}<span>${cap1(g.title)}</span></a>`)}
      ${f.ticket ? html`<a href="#monitor" data-act="ticket" data-v="${f.key}">${icon("list-checks")}<span>${f.ticket.key}, ${f.ticket.status}</span></a>` : ""}</div>` : ""}
      ${(x.problems || []).length ? html`<details><summary>Claude's wording was rejected</summary>${x.problems.join("; ")}</details>` : ""}</div>`;
  }
  const show = v => v === undefined ? "" : v === null ? "none" : typeof v === "string" ? v : JSON.stringify(v, null, 1).replace(/\n\s*/g, " ");
  function payload(r) {
    const spec = r.kind !== "meta" && own(D.plan.events, r.name) ? D.plan.events[r.name] : null, lines = [], extra = new Set(D.plan.allowed_extra_params);
    const want = k => ({ string: "text", number: "number", currency: "currency code", items: "items" }[k] || k);
    const body = r.body, keys = Object.keys(body).filter(k => k !== "event");
    if (spec) Object.keys(spec.params).forEach(k => {
      const has = own(body, k), ok = has && T.typeOk(body[k], spec.params[k]);
      if (k === "items" && has && Array.isArray(body[k])) return body[k].forEach((it, i) => Object.keys(D.plan.items_required).forEach(p => {
        const got = it && own(it, p); lines.push([`items[${i}].${p}`, got ? it[p] : undefined, want(D.plan.items_required[p]), !got || !T.typeOk(it[p], D.plan.items_required[p])]); }));
      lines.push([k, body[k], want(spec.params[k]), !ok]);
    });
    keys.filter(k => !spec || !own(spec.params, k)).forEach(k => { const pii = /\*\*\*/.test(show(body[k])); lines.push([k, body[k], pii ? "personal data" : spec && !S.har && !extra.has(k) ? "not in the plan" : "", pii || Boolean(spec && !S.har && !extra.has(k) && k !== "consent")]); });
    return html`<section><div class="sec"><h3>Payload</h3><button type="button" class="btn sm" data-act="copy" data-v="${JSON.stringify(body, null, 2)}">${icon("copy")}Copy</button></div>
      ${lines.length ? html`<dl class="kv">${lines.map(([k, v, w, bad]) => html`<div class="${bad ? "bad" : ""}"><dt>${k}</dt><dd>${v === undefined ? "missing" : typeof v === "string" && spec && w === "number" ? JSON.stringify(v) : show(v)}${bad && w ? html`<small>${v === undefined || w === "number" ? "should be " : ""}${w}</small>` : ""}</dd></div>`)}</dl>` : html`<p class="muted">No parameters.</p>`}</section>`;
  }
  function trace(r, s, m) {
    if (S.har) return r.vendor === "ga4" && !r.blocked ? html`<section><h3>Consent sent with it</h3><dl class="kv"><div><dt>Analytics</dt><dd>${r.consent}</dd></div><div><dt>Ads</dt><dd>${r.ads}</dd></div></dl></section>` : "";
    const goto = (id, l) => html`<button type="button" class="link" data-act="pick" data-v="${id}">${l}</button>`, li = (tone, i, body) => html`<li><span class="state ${tone}">${icon(i)}</span><span>${body}</span></li>`;
    if (r.kind === "push") {
      const kids = m.rows.filter(x => x.step === r.step && x.i === r.i && x.vendor === "ga4"), planned = own(D.plan.events, r.name) || r.found.length;
      if (!kids.length && !planned) return "";
      return html`<section><h3>Tags</h3><ul class="trace">${kids.length ? kids.map(h => h.kind === "held" ? li("off", "pause", html`${h.tag} held back ${goto(h.id, h.name)}`) : li(h.found.length ? "bad" : "ok", h.found.length ? "x" : "check", html`${h.tag} sent ${goto(h.id, h.name)}`)) : li("off", "minus", r.name === "page_view" ? "The Google tag sends page_view on its own." : "No tag fired on this push.")}</ul></section>`;
    }
    if (r.vendor === "ga4") { const p = m.rows.find(x => x.step === r.step && x.i === r.i && x.kind === "push"); return p ? html`<section><h3>Triggered by</h3><ul class="trace">${li("ok", "braces", goto(p.id, p.name))}</ul></section>` : ""; }
    if (r.kind === "meta") {
      if (!S.visitor.endsWith("/accept")) return "";
      const x = T.capi(m.cap, D.server).rows.find(y => y.event === r.name && y.step === r.step && y.browser_id === r.eventId), twice = x && x.status === "counted twice";
      return x && html`<section><h3>Server event</h3><dl class="kv"><div><dt>Pixel ID</dt><dd>${x.browser_id || "none"}</dd></div><div class="${twice ? "bad" : ""}"><dt>Server ID</dt><dd>${x.server_id || "none"}</dd></div><div><dt>Meta counts</dt><dd>${twice ? "2 events" : "1 event"}</dd></div></dl></section>`;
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
  const WORD = { sent: "Sent", leak: "Sent without permission", lost: "Held back, though allowed", held: "Held back, as it should be" };
  const MARK = { sent: "check", leak: "x", lost: "ban", held: "minus" };
  function consentView() {
    const n = night(), every = VISITORS.map(v => { const cap = run(n.shop, n.version, v), p = S.policy[cap.region]; return { v, share: D.mix[cap.region][cap.choice], ga4: strokes(cap, "ga4", p), meta: strokes(cap, "meta", p) }; });
    const has = (x, k) => [...x.ga4, ...x.meta].some(s => s.k === k), share = k => Math.round(100 * every.filter(x => has(x, k)).reduce((a, x) => a + x.share, 0)), edits = JSON.stringify(recover(n.version)), now = seenOf(n.shop, n.version, ""), then = seenOf(n.shop, n.version, edits);
    if (!S.cell) { const w = every.find(x => has(x, "leak")) || every.find(x => has(x, "lost")) || every[0]; S.cell = w.v + "|" + (w.meta.some(s => s.k === "leak") ? "meta" : "ga4"); }
    const [cv, cw] = S.cell.split("|"), cur = every.find(x => x.v === cv), pages = session().steps.map(s => s.step);
    const cell = (x, w) => { const l = x[w].filter(s => s.k === "leak").length, o = x[w].filter(s => s.k === "lost").length; return html`<button type="button" class="cell" data-act="cell" data-v="${x.v}|${w}" data-k="cell-${x.v}-${w}" aria-pressed="${String(S.cell === x.v + "|" + w)}" aria-label="${D.choices[x.v.split("/")[1]]}, ${VENDOR[w]}, ${l ? many(l, "leak") : o ? `${o} lost` : "OK"}">
      <span class="pgs" aria-hidden="true">${pages.map(p => { const k = ["leak", "lost", "sent", "held"].find(z => x[w].some(s => s.step === p && s.k === z)); return html`<i class="q ${k || ""}" title="${pageName(p)}">${k ? icon(MARK[k]) : ""}</i>`; })}</span>${l ? badge("bad", many(l, "leak")) : o ? badge("warn", `${o} lost`) : badge("good", "OK")}</button>`; };
    return html`${head("Consent", `GTM ${n.version} on ${n.night}`, nightSeg())}
      <div class="grid g3"><div class="card kpi"><div class="label"><i class="dot ${share("leak") ? "bad" : ""}"></i>Buyers with a leak</div><div class="row"><b class="value">${share("leak")}%</b>${share("leak") ? badge("bad", "Sent without permission") : badge("good", "None", "check")}</div></div>
      <div class="card kpi"><div class="label"><i class="dot ${share("lost") ? "warn" : ""}"></i>Buyers with lost events</div><div class="row"><b class="value">${share("lost")}%</b>${share("lost") ? badge("warn", "Allowed but held back") : badge("good", "None", "check")}</div></div>
      <div class="card hero slim"><div><div class="label">Orders GA4 sees with regional defaults</div><b class="value">${now}%${then !== now ? html` ${icon("arrow-right")} ${then}%` : ""}</b></div><a class="btn" href="#container?base=${n.version}&edits=${encodeURIComponent(edits)}">Preview${icon("arrow-right")}</a></div></div>
      <div class="split ${S.open ? "open" : ""}"><div class="pane">${Object.keys(D.regions).map(r => html`<section class="card flush"><div class="card-head"><h2>${D.regions[r]}</h2><label class="opt end"><span>Rule</span><select class="field" data-on="policy" data-r="${r}" data-k="pol-${r}">${[["opt-in", "Opt-in"], ["opt-out", "Opt-out"], ["notice", "Notice only"]].map(([v, l]) => html`<option value="${v}" ${S.policy[r] === v ? "selected" : ""}>${l}</option>`)}</select></label></div>
        <table class="matrix"><thead><tr><th>Visitor</th><th>GA4</th><th>Meta</th></tr></thead><tbody>${every.filter(x => x.v.startsWith(r + "/")).map(x => html`<tr><td><b>${D.choices[x.v.split("/")[1]]}</b><span class="sub">${(100 * x.share).toFixed(1)}% of buyers</span></td><td>${cell(x, "ga4")}</td><td>${cell(x, "meta")}</td></tr>`)}</tbody></table></section>`)}
      <div class="key">${Object.keys(WORD).map(k => html`<span><i class="q ${k}">${icon(MARK[k])}</i>${WORD[k]}</span>`)}</div></div>
      ${panel(html`<header><span class="disc">${icon("cookie")}</span><div class="grow"><h2>${D.choices[cv.split("/")[1]]}, ${VENDOR[cw]}</h2><div class="small muted">${D.regions[cv.split("/")[0]]}</div></div>${closer}</header>
      <a class="btn wide" href="#session?night=${S.night}&visitor=${cv}">${icon("workflow")}Open the event flow</a>
      ${["leak", "lost", "sent", "held"].map(k => { const l = cur[cw].filter(s => s.k === k); return l.length ? html`<section><h3>${WORD[k]} <span class="muted">${l.length}</span></h3><ul class="trace">${l.map(s => html`<li><i class="q ${k}">${icon(MARK[k])}</i><span>${s.event}</span><span class="small muted end">${pageName(s.step)}</span></li>`)}</ul></section>` : ""; })}`)}</div>`;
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
  const BUILTIN = { "2147479553": "All pages", "2147479572": "Consent start", "2147479573": "Initialization" };
  const live = () => D.nights[D.nights.length - 1].version;
  const who = k => (A.users[k] || { name: cap1(k) }).name, can = (what, k) => { const u = A.users[k || S.user]; return !!u && A.roles.actions[what][A.roles.roles.indexOf(u.role)]; };
  const actAs = () => html`<label class="opt"><span>Signed in as</span><select class="field" data-on="user" data-k="user" aria-label="Signed in as">${Object.keys(A.users).map(k => html`<option value="${k}" ${k === S.user ? "selected" : ""}>${A.users[k].name}, ${A.users[k].role}</option>`)}</select></label>`;
  const verdictOf = (p, n) => !n ? ["same", "No changes", "minus"] : p.safe ? ["yes", "Safe to publish", "shield-check"] : p.new_leaks.length || p.introduced.some(f => /critical|high/.test(f.severity)) ? ["no", "Don't publish", "triangle-alert"] : ["ask", "Check by hand", "triangle-alert"];
  const modes = () => seg("mode", S.mode, [["edit", "Editor"], ["changes", `Changes ${D.changes.length}`]], "Container");
  const lineOf = c => c.change === "changed" ? c.field === "paused" ? `${c.name}: ${c.to === "yes" ? "paused" : "resumed"}` : c.field === "consent" ? `${c.name}: ${(STATUS[c.to] || "built-in check").toLowerCase()}` : `${c.name}, ${c.field}: ${c.from || "nothing"} → ${c.to || "nothing"}` : `${c.name}: ${c.kind} ${c.change}`;

  /* ---------------------------------------------------------------- changes under review */
  const CHANGE = { review: ["warn", "Waits for approval"], approved: ["good", "Approved"], live: ["good", "Live"], rejected: ["bad", "Sent back"], withdrawn: ["", "Withdrawn"] }, VERDICT = { safe: ["good", "Safe", "check"], check: ["warn", "Check by hand", "triangle-alert"], breaks: ["bad", "Breaks", "x"] };
  const RELEASE = { approved: ["good", "Reviewed"], unapproved: ["bad", "Not reviewed"], return: ["", "Returned"], first: ["", "First seen"] };
  function changesView() {
    if (!D.changes.some(c => c.id === S.change)) S.change = (D.changes.find(c => c.status === "review") || D.changes[D.changes.length - 1]).id;
    const c = D.changes.find(x => x.id === S.change), list = D.changes.slice().reverse();
    return html`${head("Container", `GTM ${live()} is live`, modes())}
      <div class="toolbar">${actAs()}</div>
      <div class="split ${S.open ? "open" : ""}"><div class="pane"><section class="card flush"><div class="card-head">${chip("wrench", "Changes", list.length)}</div><table class="rowed"><thead><tr><th>Change</th><th class="hide-s">Replay</th><th class="r">State</th></tr></thead><tbody>
      ${list.map(x => html`<tr class="ev ${x.id === c.id ? "on" : ""}" data-act="change" data-v="${x.id}"><td><button type="button" class="link" data-act="change" data-v="${x.id}" data-k="c-${x.id}"><b>${x.title}</b></button><span class="sub">${x.id}, ${who(x.by)}, ${x.when}</span></td><td class="hide-s">${badge(...VERDICT[x.effect.verdict])}</td><td class="r">${badge(...CHANGE[x.status])}</td></tr>`)}</tbody></table></section>
      <section class="card flush"><div class="card-head">${chip("rocket", "Published in GTM", D.releases.length)}</div><table class="rowed"><thead><tr><th>Version</th><th class="hide-s">Noticed</th><th class="r">Review</th></tr></thead><tbody>
      ${D.releases.slice().reverse().map(x => html`<tr><td><button type="button" class="link" data-act="ticket" data-v="gtm:${x.version}"><b>GTM ${x.version}, ${x.name}</b></button><span class="sub">${x.by}, ${x.when}</span></td><td class="hide-s">${x.took < 5 ? "Within 5 minutes" : `After ${x.took} minutes`}</td><td class="r">${x.change ? html`<button type="button" class="badge good clear" data-act="change" data-v="${x.change}" aria-label="Open ${x.change}">${x.change}</button>` : badge(...RELEASE[x.status])}</td></tr>`)}</tbody></table></section></div>
      ${panel(changeSide(c))}</div>`;
  }
  function changeSide(c) {
    const e = c.effect, mine = c.by === S.user, opened = c.status === "review" || c.status === "approved", row = (l, a, b) => html`<tr><th scope="row">${l}</th><td class="r muted">${a}</td><td class="r"><b>${b}</b></td></tr>`;
    const li = (t, tone, i, xs) => xs.length ? html`<section><h3>${t} <span class="muted">${xs.length}</span></h3><ul class="trace">${xs.map(x => html`<li><span class="state ${tone}">${icon(i)}</span><span>${x}</span></li>`)}</ul></section>` : "";
    const approve = c.status === "review" && !mine && can("change.approve") && e.verdict !== "breaks", back = opened && !mine && can("change.approve");
    const why = c.status !== "review" ? "" : e.verdict === "breaks" ? "The replay shows that this breaks something." : mine ? "Someone else has to approve this." : !can("change.approve") ? `${Object.keys(A.users).filter(k => k !== c.by && can("change.approve", k)).map(who).join(" or ")} can approve this.` : "";
    return html`<header><span class="disc">${icon("wrench")}</span><div class="grow"><h2>${c.title}</h2><div class="small muted">${c.id}, ${who(c.by)}</div></div>${closer}</header><div class="sevs">${badge(...CHANGE[c.status])}${badge(...VERDICT[e.verdict])}</div>${c.note ? html`<p>${c.note}</p>` : ""}
      <table class="ba"><thead><tr><th></th><th class="r">GTM ${c.base}</th><th class="r">With it</th></tr></thead><tbody>${row("Health of received data", ...e.health)}${row("Purchases per 100 orders", ...e.purchases)}</tbody></table>
      ${approve || back ? html`<label class="stack"><span class="small muted">${e.verdict === "check" && approve ? "How it was checked" : "Note"}</span><input class="field" maxlength="300" data-type="note" data-k="note" value="${S.note}"></label><div class="acts">${approve ? html`<button type="button" class="btn primary" data-act="approve" data-k="approve">${icon("check")}Approve</button>` : ""}<button type="button" class="btn" data-act="sendback" data-k="sendback">Send back</button></div>` : ""}
      ${why ? html`<div class="well">${why}</div>` : ""}
      ${c.status === "approved" ? html`<button type="button" class="btn primary wide" data-act="exportChange" data-k="export">${icon("download")}Download for GTM</button>` : ""}
      ${c.edits && opened ? html`<a class="btn wide" href="#container?base=${c.base}&edits=${encodeURIComponent(JSON.stringify(c.edits))}">${icon("boxes")}Open in the editor</a>` : ""}${opened && mine ? html`<button type="button" class="btn wide" data-act="withdraw" data-k="withdraw">Withdraw</button>` : ""}
      ${li("Breaks", "bad", "x", [...e.introduced.map(f => cap1(f.title)), ...e.leaks.map(x => { const [r, k] = x.visitor.split("/"); return `${VENDOR[x.vendor]} gets ${many(x.events.length, "event")} without permission: ${D.regions[r]}, ${D.choices[k].toLowerCase()}`; })])}${li("Fixes", "ok", "check", e.fixed.map(f => cap1(f.title)))}${li("Changes", "off", "wrench", c.lines)}
      <section><h3>History</h3>${timeline(c.history.map(h => [h.when, cap1(h.what)]))}</section>`;
  }
  /* the same rules as changes.py */
  const moveChange = (status, what, more) => { const c = D.changes.find(x => x.id === S.change); Object.assign(c, { status }, more); c.history = c.history.concat({ when: D.today, what }); S.note = ""; };

  function containerView() {
    if (S.mode === "changes") return changesView();
    const from = D.containers[base()], draft = T.apply(start(), S.edits), sessions = D.sessions[shopOf(base())];
    const p = T.preview(from, draft, sessions, D.plan, D.server, S.policy, D.mix), changes = T.diff(from, draft), lint = T.lint(draft, sessions["EEA/accept"], D.plan), cv = draft.containerVersion;
    const trig = Object.fromEntries(cv.trigger.map(t => [t.triggerId, t])), changed = new Set(changes.map(c => c.kind + c.name)), avg = D.orders.reduce((a, o) => a + o[2], 0) / D.orders.length, weekly = x => euro(x / 100 * avg * D.orders.length);
    const src = S.file ? "file" : String(S.from || "");
    const pushed = [...new Set(sessions["EEA/accept"].steps.flatMap(s => s.dataLayer.map(x => x.event)).filter(e => e && !/^(gtm\.|consent_)/.test(e)))];
    const defs = r => T.defaults(cv, r, false), gpc = cv.tag.some(t => t.type === "cvt_consent_default" && T.param(t, "honourGpc") === "true");
    const delta = (l, a, b, better, f) => html`<tr><th scope="row">${l}</th><td class="r muted">${f ? f(a) : a}</td><td class="r"><b class="${a === b || !better ? "" : (better === "up" ? b > a : b < a) ? "good" : "crit"}">${f ? f(b) : b}</b></td></tr>`;
    const li = (t, tone, i, xs) => xs.length ? html`<section><h3>${t} <span class="muted">${xs.length}</span></h3><ul class="trace">${xs.map(x => html`<li><span class="state ${tone}">${icon(i)}</span><span>${x}</span></li>`)}</ul></section>` : "";
    const leakRows = [...p.new_leaks.reduce((m, x) => { const k = x.visitor + "|" + x.vendor; return m.set(k, (m.get(k) || []).concat(x.event)); }, new Map())];
    const before = p.before.hits.map(h => h.slice(0, 3).join("|")), after = p.after.hits.map(h => h.slice(0, 3).join("|")), minus = (a, b) => { const r = b.slice(); return a.filter(x => { const i = r.indexOf(x); if (i < 0) return true; r.splice(i, 1); return false; }); };
    const hitRow = x => { const [step, en, tag] = x.split("|"); return html`${en} <span class="muted small">${pageName(step)}, ${tag}</span>`; };
    const verdict = verdictOf(p, changes.length), propose = changes.length > 0 && base() === live();
    const consentOf = t => { const st = (t.consentSettings || {}).consentStatus || "NOT_SET"; return t.type === "cvt_consent_default" ? "" : st === "NOT_NEEDED" ? badge("bad", STATUS[st]) : STATUS[st] ? badge("good", STATUS[st]) : ["gaawe", "googtag"].includes(t.type) ? badge("", "Built-in check") : badge("bad", "No check"); };
    return html`${head("Container", "Try a change on recorded visits before you publish it", html`${modes()}<button type="button" class="btn" data-act="download">${icon("download")}Download for GTM</button>`)}
      <div class="toolbar"><label class="opt"><span>Live</span><select class="field" data-on="base" data-k="base">${versions.map(v => html`<option value="${v}" ${v === base() ? "selected" : ""}>GTM ${v}</option>`)}</select></label>
      <label class="opt"><span>Proposed</span><select class="field" data-on="from" data-k="from"><option value="" ${src === "" ? "selected" : ""}>Edit the live version</option>${versions.filter(v => v !== base()).map(v => html`<option value="${v}" ${src === String(v) ? "selected" : ""}>GTM ${v}${(D.releases.find(r => r.version === v) || {}).name ? ", " + D.releases.find(r => r.version === v).name : ""}</option>`)}${S.file ? html`<option value="file" selected>${S.file.name}</option>` : ""}</select></label>
      <label class="btn" tabindex="0" role="button" data-act="open" data-k="open">${icon("file-up")}Open export<input type="file" accept="application/json,.json" data-on="file" hidden></label>
      <span class="push"></span><button type="button" class="btn" data-act="undo" data-k="undo" ${S.edits.length ? "" : "disabled"}>${icon("undo-2")}Undo</button><button type="button" class="btn" data-act="redo" data-k="redo" ${S.redo.length ? "" : "disabled"}>${icon("redo-2")}Redo</button></div>
      <div class="split stay"><div class="pane">
      <section class="card flush"><div class="card-head">${chip("triangle-alert", "Problems", lint.length)}${lint.some(g => fixesFor(g, draft)) ? html`<button type="button" class="btn sm primary end" data-act="fixall" data-k="fixall">${icon("wrench")}Fix all</button>` : ""}</div><div class="list">${lint.length ? lint.map((g, i) => { const f = fixesFor(g, draft); return html`<div><div class="grow">${sev(g.severity)}<b class="line">${cap1(g.title)}</b></div>${f ? html`<button type="button" class="btn sm" data-act="edit" data-v="${JSON.stringify(f[1])}" data-k="fix-${i}">${f[0]}</button>` : badge("", "Fix in the site")}</div>`; }) : html`<div class="empty">${icon("circle-check-big")}<b>None found</b></div>`}</div></section>
      <section class="card flush"><div class="card-head">${chip("tag", "Tags", cv.tag.length)}</div><table class="tags"><thead><tr><th>Tag</th><th>Fires on</th><th class="hide-s">Consent</th><th></th></tr></thead><tbody>
      ${cv.tag.map(t => { const ids = t.firingTriggerId || [], ev = T.param(t, "eventName");
        return html`<tr class="${t.paused ? "paused" : ""}"><td><b class="nm">${t.name}</b>${changed.has("tag" + t.name) ? html` ${badge("accent", "Changed")}` : ""}<span class="sub">${t.paused ? "Paused" : ev ? `Sends ${ev}` : { googtag: "Sends page_view", html: "Custom HTML", cvt_consent_default: "Consent defaults" }[t.type] || t.type}</span>${T.table(t, "eventSettingsTable").map(r => html`<span class="sub">${r.parameter} = ${r.parameterValue}</span>`)}</td>
        <td>${ids.map(i => trig[i] ? trig[i].type === "CUSTOM_EVENT" ? html`<select class="field" data-on="listen" data-t="${i}" data-k="tr-${t.tagId}-${i}" aria-label="Event for ${trig[i].name}">${[...new Set([T.triggerEvent(trig[i]), ...pushed, ...Object.keys(D.plan.events)])].filter(Boolean).map(e => html`<option ${e === T.triggerEvent(trig[i]) ? "selected" : ""}>${e}</option>`)}</select> ` : html`${badge("", trig[i].name)} ` : html`${badge("", BUILTIN[i] || i)} `)}</td>
        <td class="hide-s">${consentOf(t)}</td>
        <td class="r">${t.type === "cvt_consent_default" ? "" : html`<button type="button" class="btn sm" data-act="edit" data-v="${JSON.stringify([{ do: t.paused ? "resume" : "pause", tag: t.tagId }])}" data-k="p-${t.tagId}" aria-label="${t.paused ? "Resume" : "Pause"} ${t.name}">${icon(t.paused ? "play" : "pause")}<span class="hide-s">${t.paused ? "Resume" : "Pause"}</span></button>`}</td></tr>`; })}</tbody></table></section>
      <section class="card flush"><div class="card-head">${chip("cookie", "Consent before the visitor answers")}</div><table><thead><tr><th>Region</th><th>Analytics</th><th>Ads</th></tr></thead><tbody>${Object.keys(D.regions).map(r => { const d = defs(r); return html`<tr><td><b>${D.regions[r]}</b></td>${["analytics_storage", "ad_storage"].map(k => html`<td><select class="field" data-on="default" data-r="${r}" data-s="${k}" data-k="d-${r}-${k}" aria-label="${D.regions[r]}, ${k === "ad_storage" ? "ads" : "analytics"}"><option value="denied" ${d[k] === "denied" ? "selected" : ""}>Denied</option><option value="granted" ${d[k] === "granted" ? "selected" : ""}>Granted</option></select></td>`)}</tr>`; })}
      <tr><td colspan="3"><label class="check"><input type="checkbox" data-on="gpc" data-k="gpc" ${gpc ? "checked" : ""}>Honour Global Privacy Control</label></td></tr></tbody></table></section></div>
      <button type="button" class="mini ${verdict[0]}" data-act="effect">${icon(verdict[2])}${verdict[1]}<span>Health ${p.before.health} → ${p.after.health}</span></button>
      <aside class="card side" id="effect" data-scroll="side" aria-label="Effect of the change"><div class="verdict-box ${verdict[0]}"><span class="disc">${icon(verdict[2])}</span><div><div class="verdict ${verdict[0]}" role="status">${verdict[1]}</div><small>${changes.length ? many(changes.length, "change") : `GTM ${base()} as it is`}</small></div></div>
      ${propose ? html`<div class="stack"><input class="field" maxlength="120" data-type="title" data-k="title" value="${S.title}" placeholder="Name this change" aria-label="Name of the change"><button type="button" class="btn primary wide" data-act="propose" data-k="propose">${icon("send")}Send for review</button></div>` : ""}
      ${p.not_simulated.length ? html`<div class="well crit">Not replayed: ${p.not_simulated.join("; ")}</div>` : ""}
      <table class="ba"><thead><tr><th></th><th class="r">Live</th><th class="r">Proposed</th></tr></thead><tbody>${delta("Health of received data", p.before.health, p.after.health, "up")}
      ${delta("Purchases per 100 orders", p.before.purchases_per_100, p.after.purchases_per_100)}${delta("GA4 revenue per week", p.before.purchases_per_100, p.after.purchases_per_100, "", weekly)}${delta("Events leaked", p.before.leaks.length, p.after.leaks.length, "down")}${delta("Events lost", p.before.losses.length, p.after.losses.length, "down")}</tbody></table>
      ${li("Breaks", "bad", "x", [...p.introduced.map(f => cap1(f.title)), ...leakRows.map(([k, e]) => { const [v, w] = k.split("|"), [r, c] = v.split("/"); return `${VENDOR[w]} gets ${many(e.length, "event")} without permission: ${D.regions[r]}, ${D.choices[c].toLowerCase()}`; })])}
      ${li("Fixes", "ok", "check", p.fixed.map(f => cap1(f.title)))}
      ${li("Hits gone", "off", "minus", minus(before, after).map(hitRow))}${li("Hits added", "ok", "plus", minus(after, before).map(hitRow))}
      ${li("Changes", "off", "wrench", changes.map(lineOf))}
      ${li("Still open", "warn", "clock", p.open.map(f => cap1(f.title)))}</aside></div>`;
  }
  const edit = es => { S.edits = S.edits.concat(es); S.redo = []; };

  /* ---------------------------------------------------------------- revenue */
  /* order row: id, minute, cents, region, choice, refunded, ga4 count, ga4 causes, meta count, meta causes, duplicates as [ID, cents], client ID */
  const LABEL = { ga4: { refund: "Refunds not sent to GA4", duplicate: "Purchase sent twice", value: "Discount missing in GA4", consent: "No analytics consent", held: "Held back, though allowed", missing: "Thank-you page never reached", leak: "Counted without consent" },
    meta: { refund: "Refunds not subtracted by Meta", duplicate: "Pixel and server IDs differ", value: "Discount missing in Meta", consent: "No ad consent", held: "Held back, though allowed", missing: "Never reached Meta", leak: "Counted without ad consent" } };
  const FIXLINK = { duplicate: ["GTM 42", "#container?base=41&from=42"], held: ["Regional defaults", ""], leak: ["Consent", "#consent"] };
  const dayOf = o => Math.floor(o[1] / 1440), col = () => S.tool === "ga4" ? 6 : 8;
  function books(orders, tool) {
    const c = tool || col(), causes = {}; let net = 0, reported = 0;
    orders.forEach(o => { const v = o[5] ? 0 : o[2]; net += v; reported += v; for (const k in o[c + 1]) { const e = o[c + 1][k]; reported += e; causes[k] = causes[k] || { cents: 0, orders: 0 }; causes[k].cents += e; causes[k].orders++; } });
    return { net, reported, causes: Object.keys(causes).map(k => Object.assign({ k }, causes[k])).sort((a, b) => a.cents - b.cents) };
  }
  const picked = () => D.orders.filter(o => S.days[dayOf(o)]);
  function filtered() { const c = col(), q = S.oq.trim().toLowerCase(); return picked().filter(o => (!S.cause || own(o[c + 1], S.cause)) && (!q || o[0].toLowerCase().includes(q))); }
  function clock(min) { return `${D.days[Math.floor(min / 1440)].slice(0, 3)} ${String(Math.floor(min % 1440 / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`; }
  function revenueView() {
    const b = books(picked()), name = VENDOR[S.tool], c = col(), list = filtered(), per = D.days.map((d, i) => books(D.orders.filter(o => dayOf(o) === i))), top = Math.max(...per.map(x => Math.max(x.net, x.reported))) || 1;
    let at = b.net; const steps = b.causes.map(x => { const a = at; at += x.cents; return Object.assign({ a, b: at }, x); }), max = Math.max(b.net, b.reported, ...steps.map(x => x.a)) || 1, W = v => (100 * v / max).toFixed(2) + "%";
    const bar = (a, z, k) => html`<div class="track"><i class="${k}" style="left:${W(Math.min(a, z))};width:${W(Math.abs(z - a))}"></i></div>`;
    const gap = b.net ? Math.round(100 * (b.reported / b.net - 1)) : 0, dups = list.reduce((a, o) => a + o[10].length, 0), all = S.days.every(Boolean);
    const link = k => { const l = FIXLINK[k]; if (!l) return ""; if (k === "duplicate") { if (S.tool === "meta") return html`<a href="#session?night=0&issue=M-02">Issue</a>`; const old = S.days[0] || S.days[1], late = S.days[3] || S.days[4]; return html`${old ? html`<a href="#container?base=40">GTM 40</a>` : ""}${old && late ? ", " : ""}${late ? html`<a href="${l[1]}">GTM 42</a>` : ""}`; }
      return html`<a href="${l[1] || "#container?base=43&edits=" + encodeURIComponent(JSON.stringify(recover(43)))}">${l[0]}</a>`; };
    return html`${head("Revenue", `${many(picked().length, "order")} matched one by one`, html`${seg("tool", S.tool, [["ga4", "GA4"], ["meta", "Meta"]], "Compare with")}<button type="button" class="btn" data-act="csv">${icon("download")}Export CSV</button>`)}
      <div class="grid g-side"><section class="card"><div class="card-head"><h2>Shop and ${name} by day</h2><span class="legend end"><i class="dot shop"></i>Shop</span><span class="legend"><i class="dot"></i>${name}</span></div>
        <div class="bars" role="group" aria-label="Days">${D.days.map((d, i) => { const x = per[i], g = x.net ? Math.round(100 * (x.reported / x.net - 1)) : 0; return html`<button type="button" class="day" data-act="day" data-v="${i}" data-k="day-${i}" aria-pressed="${String(S.days[i])}" aria-label="${d}, shop ${euro(x.net)}, ${name} ${euro(x.reported)}"><span class="tip">${euro(x.net)}<br>${euro(x.reported)}</span><span class="cols"><i class="shop" style="height:${(100 * x.net / top).toFixed(1)}%"></i><i style="height:${(100 * x.reported / top).toFixed(1)}%"></i></span><span class="lbl">${shortNight(d)}</span>${badge(g > 15 ? "bad" : g < -15 ? "warn" : "", plus(g, "%"))}</button>`; })}</div></section>
      <section class="card hero"><span class="badge">${all ? "Whole week" : many(S.days.filter(Boolean).length, "day")}</span><h2>${name} reports</h2><p class="huge num">${euro(b.reported)}</p><p>${gap ? `${Math.abs(gap)}% ${gap > 0 ? "above" : "below"} the shop's ${euro(b.net)}` : `Same as the shop's ${euro(b.net)}`}</p>
        ${S.tool === "ga4" ? html`<button type="button" class="btn" data-act="refunds" data-k="refunds" ${dups ? "" : "disabled"} title="GA4 Measurement Protocol events that take the duplicates out">Refund duplicates (${dups})</button>` : html`<a class="btn" href="#session?night=0&issue=M-02">Open the issue${icon("arrow-right")}</a>`}</section></div>
      ${S.tool === "ga4" ? watchCard() : ""}
      <section class="card flush"><div class="card-head">${chip("scale", "Why they differ")}</div><table class="bridge"><thead><tr><th>Cause</th><th class="r">Orders</th><th class="r">Amount</th><th class="b"></th><th class="hide-s">Fix</th></tr></thead><tbody>
      <tr class="total"><td>Shop, after refunds</td><td class="r">${picked().filter(o => !o[5]).length.toLocaleString("en-GB")}</td><td class="r">${euro(b.net)}</td><td class="b">${bar(0, b.net, "shop")}</td><td class="hide-s"></td></tr>
      ${steps.map(x => html`<tr class="pick ${S.cause === x.k ? "on" : ""}" data-act="cause" data-v="${x.k}"><td><button type="button" class="link" data-act="cause" data-v="${x.k}" data-k="cause-${x.k}" aria-pressed="${String(S.cause === x.k)}">${LABEL[S.tool][x.k]}</button></td><td class="r">${x.orders}</td><td class="r">${signed(x.cents)}</td><td class="b">${bar(x.a, x.b, x.cents > 0 ? "over" : "under")}</td><td class="hide-s">${link(x.k)}</td></tr>`)}
      <tr class="total"><td>${name} reports</td><td class="r">${picked().reduce((a, o) => a + o[c], 0).toLocaleString("en-GB")}</td><td class="r">${euro(b.reported)}</td><td class="b">${bar(0, b.reported, "tool")}</td><td class="hide-s"></td></tr></tbody></table></section>
      <section class="card flush block"><div class="card-head">${chip("receipt-text", "Orders", list.length.toLocaleString("en-GB"))}${S.cause ? html`<button type="button" class="badge accent clear" data-act="cause" data-v="${S.cause}" aria-label="Remove the filter ${LABEL[S.tool][S.cause]}">${LABEL[S.tool][S.cause]}${icon("x")}</button>` : ""}<span class="search end">${icon("search")}<input class="field" type="search" data-on="oq" data-k="oq" value="${S.oq}" placeholder="Order number" aria-label="Search orders"></span></div>
      ${list.length ? html`<div class="scroll"><table class="orders"><thead><tr><th>Order</th><th class="hide-s">Visitor</th><th class="r">Value</th><th class="r">${name} counted</th><th class="r">Difference</th><th class="hide-s">Cause</th></tr></thead><tbody>
      ${list.slice(0, S.shown).map(o => { const d = Object.values(o[c + 1]).reduce((a, x) => a + x, 0), why = Object.keys(o[c + 1]); return html`<tr><td><b>${o[0]}</b><span class="sub">${clock(o[1])}</span></td><td class="hide-s">${D.regions[Object.keys(D.regions)[o[3]]]}<span class="sub">${D.choices[o[4]]}</span></td><td class="r">${euro(o[2], 2)}${o[5] ? html`<span class="sub">refunded</span>` : ""}</td><td class="r">${o[c]}</td><td class="r">${d ? (d > 0 ? "+" : "") + euro(d, 2) : ""}</td><td class="hide-s">${why.length ? why.map(k => badge(o[c + 1][k] > 0 ? "bad" : "", LABEL[S.tool][k])) : badge("good", "Matches", "check")}</td></tr>`; })}</tbody></table></div>
      ${list.length > S.shown ? html`<div class="more"><button type="button" class="btn" data-act="more" data-k="more">Show ${Math.min(200, list.length - S.shown)} more</button></div>` : ""}` : html`<div class="empty">${icon("search")}<b>No orders match</b></div>`}</section>`;
  }
  /* half-hour figures in steps of three hours; the test itself runs on every half hour */
  function watchCard() {
    const w = D.watch, n = 6, sums = []; for (let i = 0; i < w.slots.length; i += n) sums.push(w.slots.slice(i, i + n).reduce((a, x) => [a[0] + x[0], a[1] + x[1]], [0, 0]));
    const top = Math.max(...sums.flat()) || 1, span = w.slots.length * w.size, X = h => (100 * h / span).toFixed(2) + "%", Y = v => 150 - 140 * v / top, pts = k => sums.map((x, i) => [(i + .5) * 700 / sums.length, Y(x[k])]), a = curve(pts(0)), b = curve(pts(1));
    const long = h => h < 1 ? `${Math.round(h * 60)} minutes` : `${h % 1 ? h.toFixed(1) : h} hours`;
    return html`<section class="card flush watch"><div class="card-head">${chip("clock", "Purchases against orders")}<span class="legend end"><i class="dot shop"></i>Orders with consent</span><span class="legend"><i class="dot"></i>GA4 purchases</span></div><div class="watch-in"><div class="flow-chart"><div class="area">${w.incidents.map(i => html`<span class="band" style="left:${X(i.from)};width:${X((i.to || span) - i.from)}"></span>`)}
      <svg viewBox="0 0 700 150" preserveAspectRatio="none" aria-hidden="true"><path class="gridline" d="M0 150H700"/><path class="line shop" d="${a}"/><path class="line" d="${b}"/></svg></div><div class="days">${D.days.map(d => html`<span>${shortNight(d)}</span>`)}</div></div>
      <ul class="caught">${w.incidents.length ? w.incidents.map(i => html`<li><span class="disc bad">${icon("triangle-alert")}</span><div><b>${i.says}</b><small>${i.since} to ${i.until || "now"}</small><small>Noticed after ${long(i.seen - i.from)}</small>${i.release ? html`<button type="button" class="link small" data-act="ticket" data-v="gtm:${i.release}">GTM ${i.release}</button>` : ""}</div></li>`) : html`<li><span class="disc">${icon("check")}</span><b>In step</b></li>`}</ul></div></section>`;
  }
  const csvCell = v => { let s = String(v); if (/^[=+@\t\r]/.test(s) || (/^-/.test(s) && !/^-\d+(\.\d+)?$/.test(s))) s = "'" + s; return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };

  function monitorView() {
    const at = along, bad = v => D.nights.some(n => n.cause === v), spans = t => {
      const out = []; let open = null;
      t.history.forEach(h => { if (/^(opened|reopened)/.test(h.what)) open = { from: h.at, k: t.severity }; else if (/^risk accepted/.test(h.what)) { out.push(Object.assign(open, { to: h.at })); open = { from: h.at, k: "accepted" }; } else if (/^closed/.test(h.what) && open) { out.push(Object.assign(open, { to: h.at })); open = null; } });
      if (open) out.push(Object.assign(open, { to: FIRST + WEEK }));
      return out;
    };
    const order = { open: 0, accepted: 1, closed: 2 }, tickets = D.tickets.filter(t => S.status === "all" || t.status === S.status).sort((a, b) => order[a.status] - order[b.status] || b.history.length - a.history.length || SEV.indexOf(a.severity) - SEV.indexOf(b.severity));
    if (!S.ticket) S.ticket = (D.tickets.find(t => t.history.some(h => /^reopened/.test(h.what))) || D.tickets[0]).fp;
    const cur = D.tickets.find(t => t.fp === S.ticket), n = k => D.tickets.filter(t => t.status === k).length, rel = S.ticket.startsWith("gtm:") ? D.releases.find(r => "gtm:" + r.version === S.ticket) : null, back = D.nights.filter(x => x.cause);
    const lane = t => html`<div class="gl">${D.releases.map(r => html`<span class="rel ${bad(r.version) ? "bad" : ""}" style="left:${at(r.at)}"></span>`)}${spans(t).map(s => html`<s class="${s.k === "accepted" ? "accepted" : TONE[s.k]}" style="left:${at(s.from)};width:${(100 * (s.to - s.from) / WEEK).toFixed(2)}%"></s>`)}</div>`;
    return html`${head("Tickets", `${D.nights[0].night} to ${D.nights[D.nights.length - 1].night}`, seg("status", S.status, [["all", "All"], ["open", `Open ${n("open")}`], ["accepted", `Accepted ${n("accepted")}`], ["closed", `Closed ${n("closed")}`]], "Status"))}
      ${back.map(x => { const r = D.releases.find(y => y.version === x.cause); return html`<button type="button" class="card alert" data-act="ticket" data-v="gtm:${r.version}"><span class="disc bad">${icon("rocket")}</span><span class="grow"><b>GTM ${r.version} brought back ${many(x.new.length, "issue")}</b><small>${r.name}, ${r.by}, ${r.when}</small></span>${r.status === "unapproved" ? badge("bad", "Not reviewed") : ""}${icon("arrow-right")}</button>`; })}
      <div class="split ${S.open ? "open" : ""}"><div class="pane"><section class="card flush"><table class="gantt"><thead><tr><th class="g-t">Ticket</th><th class="g"><div class="flags">${D.releases.map(r => html`<button type="button" class="flag ${bad(r.version) ? "bad" : ""}" style="left:${at(r.at)}" data-act="ticket" data-v="gtm:${r.version}" data-k="flag-${r.version}" aria-label="GTM ${r.version}, ${r.name}">${r.version}</button>`)}</div><div class="nights">${D.nights.map(x => html`<span>${x.night[0]}<b>${x.night.slice(1, 3)}</b></span>`)}</div></th></tr></thead><tbody>
      ${tickets.length ? tickets.map(t => html`<tr class="ev ${t.fp === S.ticket ? "on" : ""}" data-act="ticket" data-v="${t.fp}"><td><button type="button" class="link" data-act="ticket" data-v="${t.fp}" data-k="t-${t.fp}"><b>${cap1(t.title)}</b></button><span class="sub">${t.key} ${stateBadge(t)}</span></td><td class="g">${lane(t)}</td></tr>`) : html`<tr><td colspan="2" class="muted">No tickets here.</td></tr>`}</tbody></table>
      <div class="key"><span><i class="sw bad"></i>Critical</span><span><i class="sw high"></i>High</span><span><i class="sw warn"></i>Medium</span><span><i class="sw accepted"></i>Accepted</span></div></section></div>
      ${panel(rel ? releaseSide(rel) : ticketSide(cur))}</div>`;
  }
  const stateBadge = t => t.status === "closed" ? badge("good", "Closed", "check") : t.status === "accepted" ? badge("", "Accepted") : badge("bad", "Open");
  const timeline = xs => html`<ol class="steps">${xs.map(([when, what]) => html`<li><b>${what}</b><small>${when}</small></li>`)}</ol>`;
  function ticketSide(t) {
    const re = D.nights.find(n => n.cause && n.new.includes(t.fp)), book = D.recon.filter(r => r.flags.some(f => f.explained_by.includes(t.key)));
    return html`<header><span class="disc ${TONE[t.severity]}">${icon("list-checks")}</span><div class="grow"><h2>${cap1(t.title)}</h2><div class="small muted">${t.key}</div></div>${closer}</header><div class="sevs">${sev(t.severity)}${stateBadge(t)}</div>
      <p>${wordsFor(t.fp, t.fix).text || t.detail}</p><div class="fix"><span class="disc">${icon("wrench")}</span><p>${t.fix}</p></div>
      ${t.accepted ? html`<div class="well"><b>Accepted until ${t.accepted.until}</b><br>${t.accepted.reason}</div>` : ""}
      ${re || book.length ? html`<div class="links">${re ? html`<button type="button" data-act="ticket" data-v="gtm:${re.cause}">${icon("rocket")}<span>GTM ${re.cause}, ${D.releases.find(r => r.version === re.cause).name}</span></button>` : ""}${book.length ? html`<a href="#revenue">${icon("wallet")}<span>Orders off on ${book.map(r => r.day).join(", ")}</span></a>` : ""}</div>` : ""}
      ${t.status === "open" && can("finding.accept") ? S.accept ? html`<div class="stack"><input class="field" maxlength="300" data-type="note" data-k="reason" value="${S.note}" placeholder="Why this can wait" aria-label="Reason"><label class="stack"><span class="small muted">Accept until</span><input class="field" type="date" id="until" value="2027-01-31" min="2026-12-08" max="2027-12-07"></label><button type="button" class="btn primary wide" data-act="accepted" data-k="accepted">Accept</button></div>` : html`<button type="button" class="btn wide" data-act="accept" data-k="accept">${icon("clock")}Accept for now</button>` : ""}
      <section><h3>History</h3>${timeline(t.history.map(h => [h.when, cap1(h.what)]))}</section>`;
  }
  function releaseSide(r) {
    const prev = r.version - 1, d = T.diff(D.containers[prev], D.containers[r.version]), hit = D.nights.find(n => n.cause === r.version);
    return html`<header><span class="disc ${hit ? "bad" : ""}">${icon("rocket")}</span><div class="grow"><h2>GTM ${r.version}</h2><div class="small muted">${r.by}, ${r.when}</div></div>${closer}</header><p>${r.name}</p><div class="sevs">${r.change ? html`<a class="badge good" href="#container?change=${r.change}">Reviewed as ${r.change}</a>` : badge(...RELEASE[r.status])}${hit ? badge("bad", `Brought back an issue on ${hit.night}`) : ""}</div>
      <a class="btn wide" href="#container?base=${prev}&from=${r.version}">${icon("boxes")}Preview against GTM ${prev}</a>
      <section><h3>Changes</h3>${timeline(d.map(c => c.change === "changed" ? [`${c.from || "nothing"} → ${c.to || "nothing"}`, `${c.name}, ${c.field}`] : [`${cap1(c.kind)} ${c.change}`, c.name]))}</section>`;
  }

  /* ---------------------------------------------------------------- settings */
  const A = D.admin, SVC = { Browser: "search", "GTM API": "boxes", "GA4 Data API": "send", "Meta Insights": "target", Webhook: "plug", "Shop orders": "shopping-cart", Jira: "list-checks", Slack: "send", Claude: "wrench" };
  const card = (i, l, body, n) => html`<section class="card flush"><div class="card-head">${chip(i, l, n)}</div><div class="scroll">${body}</div></section>`;
  const TABS = {
    plan: ["Tracking plan", () => planView()],
    schedule: ["Schedule", () => card("calendar-clock", "Every night", html`<div class="list">${[["Nightly audit", String(A.settings.audit_hour).padStart(2, "0") + ":00 UTC"], ["Reconciliation", String(A.settings.recon_hour).padStart(2, "0") + ":00 UTC"], ["Purchase watch", A.settings.watch ? "Every 30 minutes" : "Off"], ["Flag a gap above", Math.round(100 * A.settings.recon_tolerance) + "%"], ["Alerts go to", A.settings.alert_channel], ["Ticket project", A.settings.ticket_project]].map(([k, v]) => html`<div><span class="grow">${k}</span><b class="num">${v}</b></div>`)}</div>`)],
    access: ["Access", () => html`${card("users", "People", html`<div class="list">${Object.values(A.users).map(u => html`<div><span class="avatar">${u.name.split(" ").map(x => x[0]).join("").slice(0, 2)}</span><b class="grow">${u.name}</b>${badge("accent", u.role)}</div>`)}</div>`)}
      ${card("shield-check", "Permissions", html`<table><thead><tr><th>Permission</th>${A.roles.roles.map(r => html`<th>${cap1(r)}</th>`)}</tr></thead><tbody>${Object.entries(A.roles.actions).map(([k, v]) => html`<tr><td><b>${k}</b></td>${v.map(x => html`<td><span class="state ${x ? "ok" : "off"}" role="img" aria-label="${x ? "Yes" : "No"}">${icon(x ? "check" : "minus")}</span></td>`)}</tr>`)}</tbody></table>`)}`],
    integrations: ["Integrations", () => html`<div class="grid g3">${A.integrations.map(i => html`<section class="card svc"><div class="card-head"><span class="disc">${icon(SVC[i.name] || "plug")}</span><h2>${i.name}</h2><span class="end">${badge(i.mode === "mock" ? "warn" : i.mode === "live" ? "good" : "", i.mode === "mock" ? "Mock" : cap1(i.mode))}</span></div><div class="value num">${i.calls}</div><div class="small muted">calls this week</div><div class="wraps">${i.env.map(e => html`<code>${e}</code>`)}</div></section>`)}</div>`],
    jobs: ["Jobs", () => card("cog", "Jobs", html`<table><thead><tr><th>Job</th><th>For</th><th>State</th><th class="r">Attempts</th></tr></thead><tbody>${A.jobs.slice().reverse().map(j => html`<tr><td><b>${j.kind}</b><span class="sub nowrap">No. ${j.id}, ${j.at}</span></td><td class="what">${j.what}${j.error ? html`<span class="sub">First try: ${j.error}</span>` : ""}</td><td>${badge(j.status === "done" ? "good" : j.status === "dead" ? "bad" : "accent", cap1(j.status))}</td><td class="r">${j.attempts}</td></tr>`)}</tbody></table>`, A.jobs.length)],
    audit: ["Audit log", () => html`<section class="card flush"><div class="card-head">${chip("scroll-text", "Audit log", A.audit.length)}<span class="end">${A.verify.ok ? badge("good", "Hash chain intact", "check") : badge("bad", `Hash chain broken at entry ${A.verify.broken_at}`)}</span></div><div class="scroll"><table><thead><tr><th>Action</th><th>Target</th><th>Detail</th><th>Hash</th></tr></thead><tbody>${A.audit.map(e => html`<tr><td>${badge(e.action === "refused" ? "bad" : "", e.action)}<span class="sub nowrap">${e.actor}, ${e.at}</span></td><td>${e.target}</td><td>${Object.entries(e.detail || {}).filter(x => x[1] !== null).map(([k, v]) => `${k}: ${show(v)}`).join(", ")}</td><td class="nowrap"><code>${e.hash}</code></td></tr>`)}</tbody></table></div></section>`],
    logs: ["Logs", () => card("server", "Logs", html`<pre>${A.logs.map(l => JSON.stringify(l)).join("\n")}</pre>`)]
  };
  /* ---------------------------------------------------------------- the tracking plan */
  const TYPES = [["string", "Text"], ["number", "Number"], ["currency", "Currency"], ["items", "Items"]], copyOf = x => JSON.parse(JSON.stringify(x));
  const planNow = () => S.plan || D.plan;
  const editPlan = fn => { S.plan = S.plan || copyOf(D.plan); fn(S.plan); if (!S.visit && !H.planDiff(D.plan, S.plan).length) S.plan = null; };
  const onEvent = fn => editPlan(p => fn(p.events[S.event]));
  function planEffect(p) {
    const cap = S.visit ? S.visit.cap : run(D.nights[D.nights.length - 1].shop, live(), "EEA/accept"), test = x => S.visit ? H.check(cap, x) : T.audit(cap, x), a = test(D.plan), b = test(p), k = f => [f.rule, f.step, f.event, f.title].join("|"), A2 = new Set(a.findings.map(k)), B = new Set(b.findings.map(k));
    return { before: T.health(T.countOf(a.findings)), after: T.health(T.countOf(b.findings)), flags: b.findings.filter(f => !A2.has(k(f))), clears: a.findings.filter(f => !B.has(k(f))) };
  }
  function planView() {
    const p = planNow(), names = Object.keys(p.events), lines = S.plan ? H.planDiff(D.plan, p) : [], edits = can("plan.edit");
    if (!names.includes(S.event)) S.event = names[0];
    return html`<div class="toolbar">${actAs()}<span class="push"></span><label class="btn" tabindex="0" role="button" data-act="open" data-k="learn">${icon("file-up")}Draft from a recording<input type="file" accept=".har,.json,application/json" data-on="learn" hidden></label><button type="button" class="btn" data-act="planFile">${icon("download")}Download</button></div>
      <div class="split ${S.open ? "open" : ""}"><div class="pane">${S.plan ? planChanges(p, lines, edits) : ""}
      <section class="card flush"><div class="card-head">${chip("table-properties", "Events", names.length)}<span class="small muted">${S.visit ? S.visit.cap.site : `Version ${S.planVersion}`}</span>${edits ? html`<span class="end add"><input class="field" maxlength="40" data-on="addEvent" data-k="addEvent" placeholder="Add an event" aria-label="Add an event"></span>` : ""}</div><table class="rowed"><thead><tr><th>Event</th><th>Parameters</th></tr></thead><tbody>${names.map(k => { const e = p.events[k]; return html`<tr class="ev ${k === S.event ? "on" : ""}" data-act="event" data-v="${k}"><td><button type="button" class="link" data-act="event" data-v="${k}" data-k="ev-${k}"><b>${k}</b></button><span class="sub">${e.steps.map(pageName).join(", ")}</span></td><td class="wraps">${Object.keys(e.params).map(x => badge("", x))}</td></tr>`; })}</tbody></table></section>
      ${card("ban", "Never sent", html`<div class="tagsline">${p.pii_param_names.map(x => badge("bad", x))}</div>`)}
      ${S.planLog.length ? card("clock", "Versions", html`<div class="list">${S.planLog.slice().reverse().map(v => html`<div><div class="grow"><b>Version ${v.version}</b><div class="small muted">${v.by}, ${v.lines.join(", ")}</div></div></div>`)}</div>`, S.planLog.length) : ""}</div>
      ${panel(eventSide(p, edits))}</div>`;
  }
  function planChanges(p, lines, edits) {
    const e = planEffect(p), li = (tone, i, f) => html`<li><span class="state ${tone}">${icon(i)}</span><span>${cap1(f.title)}</span></li>`, some = (l, tone, i, xs) => xs.length ? html`<section><h3>${l} <span class="muted">${xs.length}</span></h3><ul class="trace">${xs.slice(0, 6).map(f => li(tone, i, f))}${xs.length > 6 ? html`<li class="muted">and ${xs.length - 6} more</li>` : ""}</ul></section>` : "";
    return html`<section class="card draft"><div class="card-head">${chip("scan-search", S.visit ? "Draft plan" : "Unsaved changes", S.visit ? undefined : lines.length)}<span class="end acts"><button type="button" class="btn sm" data-act="dropPlan" data-k="dropPlan">Discard</button>${S.visit || !edits ? "" : html`<button type="button" class="btn sm primary" data-act="savePlan" data-k="savePlan">Save version ${S.planVersion + 1}</button>`}</span></div>
      <div class="draft-in"><section><h3>${S.visit ? "The recording under this plan" : "Changes"}</h3>${S.visit ? html`<p><b class="value">${e.after}</b></p><p class="small muted">health, ${many(Object.keys(p.events).length, "event")} planned</p>` : html`<ul class="trace">${lines.map(l => html`<li><span class="state off">${icon("wrench")}</span><span>${l}</span></li>`)}</ul>`}</section>
      ${S.visit ? "" : html`<section><h3>Last audit under this plan</h3><p class="row"><b class="value">${e.before}</b>${e.after === e.before ? "" : html`${icon("arrow-right")}<b class="value">${e.after}</b>`}</p></section>`}${some("Would flag", "bad", "x", S.visit ? H.check(S.visit.cap, p).findings : e.flags)}${S.visit ? "" : some("Would clear", "ok", "check", e.clears)}</div></section>`;
  }
  function eventSide(p, edits) {
    const k = S.event, e = p.events[k], pages = S.visit ? [...new Set(Object.values(p.events).flatMap(x => x.steps))] : Object.keys(PAGE), off = edits ? "" : "disabled";
    return html`<header><span class="disc">${icon("tag")}</span><div class="grow"><h2>${k}</h2></div>${closer}</header>
      <section><h3>Pages</h3><div class="picks">${pages.map(s => html`<label class="check"><input type="checkbox" data-on="page" data-v="${s}" data-k="pg-${s}" ${e.steps.includes(s) ? "checked" : ""} ${off}>${pageName(s)}</label>`)}</div></section>
      <section><h3>Parameters</h3><div class="params">${Object.entries(e.params).map(([n, t]) => html`<div><b>${n}</b><select class="field" data-on="type" data-v="${n}" data-k="ty-${n}" aria-label="Type of ${n}" ${off}>${TYPES.map(([v, l]) => html`<option value="${v}" ${v === t ? "selected" : ""}>${l}</option>`)}</select>${edits ? html`<button type="button" class="tool" data-act="dropParam" data-v="${n}" aria-label="Remove ${n}">${icon("x")}</button>` : ""}</div>`)}${edits ? html`<input class="field" maxlength="40" data-on="addParam" data-k="addParam" placeholder="Add a parameter" aria-label="Add a parameter">` : ""}</div></section>
      <label class="stack"><span class="small muted">Counted once per</span><select class="field" data-on="once" data-k="once" ${off}><option value="">Every hit counts</option>${Object.keys(e.params).filter(n => e.params[n] === "string").map(n => html`<option ${n === e.once_per ? "selected" : ""}>${n}</option>`)}</select></label>
      ${edits && Object.keys(p.events).length > 1 ? html`<button type="button" class="btn wide" data-act="dropEvent" data-k="dropEvent">Remove the event</button>` : ""}`;
  }
  const settingsView = () => html`${head("Settings", D.site, "")}<nav class="seg" aria-label="Settings">${Object.entries(TABS).map(([k, t]) => html`<a href="#settings/${k}" ${k === tab ? html`aria-current="page"` : ""}>${t[0]}</a>`)}</nav>${TABS[tab][1]()}`;

  /* ---------------------------------------------------------------- drawing and events */
  const DRAW = { overview: overviewView, session: sessionView, consent: consentView, container: containerView, revenue: revenueView, monitor: monitorView, settings: settingsView };
  const drawer = () => matchMedia("(max-width:1240px)").matches;
  function render() {
    const a = document.activeElement, key = a && a.dataset ? a.dataset.k : null, sel = a && a.type === "search" ? a.selectionStart : null, scroll = {};
    document.querySelectorAll("[data-scroll],.seg").forEach((e, i) => { scroll[e.dataset.scroll || "seg" + i] = [e.scrollTop, e.scrollLeft]; });
    app.innerHTML = put(DRAW[view]());
    document.querySelectorAll("[data-scroll],.seg").forEach((e, i) => { const was = scroll[e.dataset.scroll || "seg" + i]; if (render.view === view && was && !(e.dataset.scroll === "side" && render.pick !== S.pick + S.cell + S.ticket + S.change + S.event)) { e.scrollTop = was[0]; e.scrollLeft = was[1]; } else if (e.classList.contains("seg")) { const on = e.querySelector("[aria-pressed=true],[aria-current]"); if (on) e.scrollLeft = on.offsetLeft - e.offsetLeft - 60; } });
    const count = { session: issues().length, container: D.changes.filter(c => c.status === "review").length, monitor: D.tickets.filter(t => t.status === "open").length };
    document.getElementById("nav").innerHTML = put(NAV.map(([v, i]) => html`<a href="#${v}" ${v === view ? html`aria-current="page"` : ""}><span class="ico">${icon(i)}</span><span>${NAMES[v]}</span>${count[v] ? html`<span class="count" aria-label="${count[v]} open">${count[v]}</span>` : ""}</a>`));
    document.getElementById("gear").toggleAttribute("aria-current", view === "settings");
    document.title = `${NAMES[view]} · Tally`;
    const opened = S.open && !render.open && drawer() && app.querySelector(".split.open .side");
    if (opened) { render.back = key; app.querySelector(".closer").focus(); }
    else { const k = render.open && !S.open && drawer() ? render.back : key, e = k && [...document.querySelectorAll("[data-k]")].find(x => x.dataset.k === k); if (e) { e.focus({ preventScroll: true }); if (sel !== null) e.setSelectionRange(sel, sel); } }
    const d = app.querySelector("dialog");
    if (d) { d.addEventListener("close", () => { if (S.dialog) ACT.shut(), render(); }); d.showModal(); if (S.harError) d.querySelector(".drop").focus(); }
    else if (render.dialog) { const e = app.querySelector("[data-k=audit]"); if (e) e.focus({ preventScroll: true }); }
    render.dialog = S.dialog; render.view = view; render.pick = S.pick + S.cell + S.ticket + S.change + S.event; render.open = S.open;
    write();
  }
  const ACT = {
    audit: () => { S.dialog = true; S.harError = ""; }, shut: () => { S.dialog = false; S.harError = ""; },
    sample: () => { S.dialog = false; if (view === "session") openRecording(D.sample, true); else { location.hash = "#session?from=sample"; return false; } },
    metric: v => { S.metric = v; }, status: v => { S.status = v; }, list: v => { S.list = v; }, channel: v => { S.channel = v; }, clear: () => { S.q = ""; S.channel = "all"; S.issues = false; },
    pick: v => { S.pick = v; S.open = true; }, close: () => { S.open = false; }, copy: v => { copyText(v); return false; },
    copyIssues: () => { copyText(issues().map(f => `- [ ] **${sevWord[f.severity]}** ${cap1(f.title)} (${f.step})\n  ${f.fix}${f.ticket ? ` ${f.ticket.key}` : ""}`).join("\n")); return false; },
    effect: () => { document.getElementById("effect").scrollIntoView({ block: "start" }); return false; },
    cell: v => { S.cell = v; S.open = true; },
    edit: v => edit(JSON.parse(v)),
    fixall: () => { for (let i = 0; i < 40; i++) { const d = T.apply(start(), S.edits), f = T.lint(d, D.sessions[shopOf(base())]["EEA/accept"], D.plan).map(g => fixesFor(g, d)).find(Boolean); if (!f) break; edit(f[1]); } },
    undo: () => { S.redo.push(S.edits[S.edits.length - 1]); S.edits = S.edits.slice(0, -1); }, redo: () => { S.edits = S.edits.concat(S.redo.pop()); },
    download: () => { save("container.json", JSON.stringify(T.apply(start(), S.edits), null, 2), "application/json"); return false; },
    mode: v => { S.mode = v; S.open = false; }, change: v => { S.change = v; S.open = true; S.note = ""; S.mode = "changes"; },
    propose: () => {
      if (S.title.trim().length < 3) { say("Name the change first"); return false; }
      if (!can("change.propose")) { say(`${who(S.user)} can't propose changes`); return false; }
      const from = D.containers[base()], draft = T.apply(start(), S.edits), p = T.preview(from, draft, D.sessions[shopOf(base())], D.plan, D.server, S.policy, D.mix), id = `C-${D.changes.length + 1}`, m = new Map(), brief = f => ({ severity: f.severity, title: f.title });
      p.new_leaks.forEach(x => { const k = x.visitor + "|" + x.vendor; m.set(k, (m.get(k) || []).concat(x.event)); });
      D.changes.push({ id, title: S.title.trim(), note: "", by: S.user, when: D.today, base: base(), status: "review", edits: S.file || S.from ? null : S.edits.slice(), draft, lines: T.diff(from, draft).map(lineOf),
        effect: { verdict: { yes: "safe", ask: "check", no: "breaks" }[verdictOf(p, 1)[0]], fixed: p.fixed.map(brief), introduced: p.introduced.map(brief), leaks: [...m].map(([k, events]) => ({ visitor: k.split("|")[0], vendor: k.split("|")[1], events })), health: [p.before.health, p.after.health], purchases: [p.before.purchases_per_100, p.after.purchases_per_100] },
        history: [{ when: D.today, what: `proposed by ${who(S.user)}` }] });
      Object.assign(S, { title: "", mode: "changes", change: id, open: true }); say("Sent for review");
    },
    approve: () => { const c = D.changes.find(x => x.id === S.change), note = S.note.trim(); if (c.effect.verdict === "check" && !note) { say("Say how it was checked"); return false; } moveChange("approved", `approved by ${who(S.user)}${note ? ": " + note : ""}`); say("Approved"); },
    sendback: () => { const note = S.note.trim(); if (!note) { say("Say why in the note"); const e = app.querySelector("[data-k=note]"); if (e) e.focus(); return false; } moveChange("rejected", `sent back by ${who(S.user)}: ${note}`); },
    withdraw: () => moveChange("withdrawn", `withdrawn by ${who(S.user)}`),
    exportChange: () => { const c = D.changes.find(x => x.id === S.change); save(`${c.id}.json`, JSON.stringify(c.draft || T.apply(D.containers[c.base], c.edits || []), null, 2), "application/json"); return false; },
    accept: () => { S.accept = true; S.note = ""; }, accepted: () => {
      const t = D.tickets.find(x => x.fp === S.ticket), until = document.getElementById("until").value, reason = S.note.trim();
      if (!reason || !/^\d{4}-\d\d-\d\d$/.test(until)) { say(reason ? "Pick a date" : "Say why it can wait"); return false; }
      Object.assign(t, { status: "accepted", accepted: { by: S.user, reason, until }, history: t.history.concat({ at: FIRST + WEEK, when: D.today, what: `risk accepted by ${who(S.user)} until ${until}` }) }); S.accept = false; S.note = "";
    },
    event: v => { S.event = v; S.open = true; }, dropParam: v => onEvent(e => { delete e.params[v]; if (e.once_per === v) delete e.once_per; }), dropEvent: () => editPlan(p => { delete p.events[S.event]; }),
    dropPlan: () => { S.plan = S.visit = null; }, planFile: () => { save("tracking-plan.json", JSON.stringify(planNow(), null, 1), "application/json"); return false; },
    savePlan: () => { const lines = H.planDiff(D.plan, S.plan); S.planVersion++; S.planLog.push({ version: S.planVersion, by: who(S.user), lines }); D.plan = S.plan; S.plan = null; caches.forEach(m => m.clear()); say(`Version ${S.planVersion} saved`); },
    tool: v => { S.tool = v; S.cause = null; S.shown = 50; }, day: v => { const i = Number(v), only = S.days.filter(Boolean).length === 1 && S.days[i], all = S.days.every(Boolean); S.days = only ? S.days.map(() => true) : all ? S.days.map((_, j) => j === i) : S.days.map((d, j) => j === i ? !d : d); S.shown = 50; },
    cause: v => { S.cause = S.cause === v ? null : v; S.shown = 50; }, more: () => { S.shown += 200; },
    csv: () => { const c = col(); save("orders.csv", [["order", "time", "region", "consent", "value", "refunded", "counted", "difference", "causes"], ...filtered().map(o => [o[0], clock(o[1]), D.regions[Object.keys(D.regions)[o[3]]], D.choices[o[4]], (o[2] / 100).toFixed(2), o[5] ? "yes" : "no", o[c], (Object.values(o[c + 1]).reduce((a, x) => a + x, 0) / 100).toFixed(2), Object.keys(o[c + 1]).join(" + ")])].map(r => r.map(csvCell).join(",")).join("\n") + "\n", "text/csv"); return false; },
    refunds: () => { save("refunds.ndjson", filtered().flatMap(o => (o[11] ? o[10] : []).map(([tx, cents]) => JSON.stringify({ client_id: o[11], events: [{ name: "refund", params: { transaction_id: tx, currency: D.plan.currency, value: cents / 100 } }] }) + "\n")).join(""), "application/x-ndjson"); return false; },
    ticket: v => { S.ticket = v; S.open = true; S.accept = false; if (view === "monitor") return; S.status = "all"; goTo = true; location.hash = "#monitor"; return false; }, openNight: v => {
      S.har = null; S.night = Number(v); S.pick = S.cell = null; S.base = D.nights[v].version; S.from = S.file = null; S.edits = []; S.redo = [];
      if (view !== "session" && view !== "consent") { location.hash = "#session?night=" + v; return false; }
    }
  };
  const ON = {
    region: e => { const c = S.visitor.split("/")[1]; S.visitor = `${e.value}/${own(D.mix[e.value], c) ? c : "accept"}`; S.pick = null; }, choice: e => { S.visitor = S.visitor.split("/")[0] + "/" + e.value; S.pick = null; },
    policy: e => { S.policy[e.dataset.r] = e.value; }, base: e => { S.base = Number(e.value); if (S.from === S.base) S.from = null; S.edits = []; S.redo = []; }, from: e => { S.file = e.value === "file" ? S.file : null; S.from = Number(e.value) || null; S.edits = []; S.redo = []; },
    listen: e => edit([{ do: "listen", trigger: e.dataset.t, event: e.value }]), gpc: e => edit([{ do: "gpc", on: e.checked }]),
    default: e => { const d = Object.assign({}, T.defaults(T.apply(start(), S.edits).containerVersion, e.dataset.r, false), { [e.dataset.s]: e.value }); edit([Object.assign({ do: "default", region: e.dataset.r }, d)]); },
    user: e => { S.user = e.value; S.accept = false; }, learn: e => { openDraft(e.files[0]); return false; },
    page: e => onEvent(x => { const on = x.steps.filter(s => s !== e.dataset.v); if (e.checked) on.push(e.dataset.v); if (on.length) x.steps = Object.keys(PAGE).filter(s => on.includes(s)).concat(on.filter(s => !own(PAGE, s))); else say("An event needs a page"); }),
    type: e => onEvent(x => { x.params[e.dataset.v] = e.value; if (x.once_per === e.dataset.v && e.value !== "string") delete x.once_per; }), once: e => onEvent(x => { if (e.value) x.once_per = e.value; else delete x.once_per; }),
    addParam: e => { const n = e.value.trim(); if (!n) return false; if (!/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(n)) { say("Letters, digits and underscores"); return false; } onEvent(x => { if (!own(x.params, n)) x.params[n] = n === "currency" ? "currency" : n === "items" ? "items" : "string"; }); },
    addEvent: e => { const n = e.value.trim(); if (!n) return false; if (!/^[a-z][a-z0-9_]{0,39}$/.test(n)) { say("Lower case, digits and underscores"); return false; } editPlan(p => { if (!own(p.events, n)) p.events[n] = { steps: [S.visit ? Object.values(p.events)[0].steps[0] : "home"], params: {} }; }); S.event = n; S.open = true; },
    file: e => { openFile(e.files[0]); return false; }, har: e => { openHar(e.files[0]); return false; }
  };
  async function openHar(f) {
    if (!f) return;
    const turn = openHar.turn = (openHar.turn || 0) + 1, label = app.querySelector(".drop b");
    if (label) label.textContent = "Reading the file";
    try {
      const har = await readHar(f);
      if (turn !== openHar.turn) return;
      openRecording(har, false);
      if (view === "session") return render();
      location.hash = "#session?from=file";
    } catch (e) { if (turn !== openHar.turn) return; S.dialog = true; S.harError = e instanceof H.NotHar ? e.message : "That file could not be read."; if (!["session", "overview"].includes(view)) location.hash = "#overview"; else render(); }
  }
  async function readHar(f) {
    if (f.size > 2e8) throw new H.NotHar("That file is larger than 200 MB. Record a shorter visit.");
    try { return JSON.parse((await f.text()).replace(/^\uFEFF/, "")); } catch (e) { throw new H.NotHar("That is not a HAR file."); }
  }
  async function openDraft(f) {
    if (!f) return;
    try { const cap = H.read(await readHar(f), D.plan), d = H.draft(cap, D.plan); S.visit = { cap }; S.plan = d.plan; S.event = null; S.open = false; render(); say(d.left_out.length ? `Left out as personal data: ${d.left_out.join(", ")}` : "Draft ready"); }
    catch (e) { say(e instanceof H.NotHar ? e.message : "That file could not be read."); }
  }
  addEventListener("dragover", ev => { if (ev.dataTransfer && [...ev.dataTransfer.types].includes("Files")) ev.preventDefault(); });
  addEventListener("drop", ev => { const f = ev.dataTransfer && ev.dataTransfer.files[0]; if (!f) return; ev.preventDefault(); if (view === "container" && !/\.har$/i.test(f.name)) openFile(f); else openHar(f); });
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
    if (ev.target.tagName === "DIALOG") { ACT.shut(); return render(); }
    const menu = document.querySelector(".menu[open]");
    if (menu && !menu.contains(ev.target)) menu.open = false;
    const el = ev.target.closest("[data-act]");
    if (!el || !app.contains(el) || el.disabled || (ev.target.closest("a") && !ev.target.closest("a[data-act]"))) return;
    if (el.dataset.act === "open") return;
    if (el.tagName === "A") ev.preventDefault();
    if (ACT[el.dataset.act](el.dataset.v) !== false) render();
  });
  document.addEventListener("change", ev => { const f = ON[ev.target.dataset.on]; if (f && f(ev.target) !== false) render(); });
  document.addEventListener("input", ev => { const k = ev.target.dataset.on; if (ev.target.dataset.type) { S[ev.target.dataset.type] = ev.target.value; return; } if (k === "q" || k === "oq") { S[k] = ev.target.value; S.shown = 50; render(); } });
  document.addEventListener("keydown", ev => {
    if (S.dialog && !(ev.target.dataset && ev.target.dataset.act === "open")) return;
    if (ev.key === "Tab" && !S.dialog && S.open && drawer()) {
      const all = [...app.querySelectorAll(".split.open .side :is(a, button, summary, select)")], i = all.indexOf(document.activeElement);
      if (all.length && (i < 0 || (ev.shiftKey ? i === 0 : i === all.length - 1))) { ev.preventDefault(); all[ev.shiftKey ? all.length - 1 : 0].focus(); }
      return;
    }
    if (ev.key === "Escape" && !S.dialog) { const m = document.querySelector(".menu[open]"); if (m) m.open = false; else if (S.open) { S.open = false; render(); } return; }
    const b = ev.target;
    if (b.dataset && b.dataset.act === "open" && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); b.querySelector("input").click(); return; }
    if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && b.closest && b.closest("tr.ev")) {
      const all = [...app.querySelectorAll("tr.ev")], to = all[all.indexOf(b.closest("tr.ev")) + (ev.key === "ArrowDown" ? 1 : -1)];
      if (!to) return;
      ev.preventDefault();
      const next = to.querySelector("button");
      next.focus();
      ACT[to.dataset.act](to.dataset.v);
      if (drawer()) S.open = false;
      render();
      const now = document.activeElement; if (now && now.scrollIntoView) now.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "/" && !/INPUT|SELECT/.test(b.tagName)) { const s = app.querySelector("input[type=search]"); if (s) { ev.preventDefault(); s.focus(); } }
    else if (view === "container" && (ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "z") { const k = ev.shiftKey ? "redo" : "undo"; if (S.mode === "edit" && S[ev.shiftKey ? "redo" : "edits"].length) { ev.preventDefault(); ACT[k](); render(); } }
  });
  const store = { get: () => { try { return localStorage.getItem("ta-theme"); } catch (e) { return null; } }, set: v => { try { localStorage.setItem("ta-theme", v); } catch (e) { /* private mode */ } } };
  const paint = () => { document.documentElement.dataset.theme = store.get() || "light"; };
  document.getElementById("theme").addEventListener("click", () => { store.set(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); paint(); });
  let goTo = false;
  addEventListener("hashchange", () => { S.open = goTo; goTo = false; read(); render(); scrollTo(0, 0); reveal(); });
  document.querySelector("a[href='#app']").addEventListener("click", ev => { ev.preventDefault(); app.focus(); });
  /* a linked issue starts in view */
  function reveal() { const row = S.open && app.querySelector("tr.on"); if (row) row.scrollIntoView({ block: "center" }); }
  paint(); read(); render(); reveal();
})();
