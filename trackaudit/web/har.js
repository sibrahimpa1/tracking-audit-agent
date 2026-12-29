/* Reads a HAR file in the page: the same code as har.py and the request parsers in sitewalk.py.
   tests/test_har.py runs both on the same files. Nothing here talks to a server. */
(function (root, T) {
  "use strict";
  const MAX_EVENTS = 2000, SEV = ["critical", "high", "medium", "low"];
  const isObj = v => v !== null && typeof v === "object" && !Array.isArray(v), own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const STANDARD = ["AddPaymentInfo", "AddToCart", "AddToWishlist", "CompleteRegistration", "InitiateCheckout", "Lead", "Purchase", "Search", "StartTrial", "Subscribe", "ViewContent"];
  const ITEM_KEYS = { id: "item_id", nm: "item_name", br: "item_brand", ca: "item_category", c2: "item_category2", c3: "item_category3", c4: "item_category4", c5: "item_category5",
    va: "item_variant", pr: "price", qt: "quantity", cp: "coupon", ds: "discount", ln: "item_list_name", li: "item_list_id", lp: "index", lo: "location_id", af: "affiliation" };
  class NotHar extends Error {}

  /* fields with an empty value are left out, as in Python's parse_qsl */
  const fieldsOf = text => { const out = {}; for (const [k, v] of new URLSearchParams((text || "").replace(/^\?/, "%3F"))) if (v !== "") out[k] = v; return out; };
  const linesOf = text => (text || "").split(/\r\n|\r|\n/).filter(l => l.trim());
  function number(v) { return /^-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$/.test(v) && Number.isFinite(Number(v)) ? Number(v) : v; }
  function item(text) {
    const out = {}, names = {};
    text.replace(/~~/g, "\0").split("~").forEach(part => {
      const key = part.slice(0, 2), value = part.slice(2).replace(/\0/g, "~");
      if (own(ITEM_KEYS, key)) out[ITEM_KEYS[key]] = ["price", "quantity", "discount", "index"].includes(ITEM_KEYS[key]) ? number(value) : value;
      else if (/^k[0-9]$/.test(key)) names[key[1]] = value;
      else if (/^v[0-9]$/.test(key) && own(names, key[1])) out[names[key[1]]] = value;
    });
    return out;
  }
  function hitOf(f) {
    const params = {}, items = [], gcs = f.gcs || "";
    Object.keys(f).forEach(k => {
      if (k.startsWith("ep.")) params[k.slice(3)] = f[k];
      else if (k.startsWith("epn.")) params[k.slice(4)] = number(f[k]);
      else if (/^pr[0-9]{1,3}$/.test(k)) items.push([Number(k.slice(2)), item(f[k])]);
    });
    if (own(f, "cu")) params.currency = f.cu;
    if (items.length) params.items = items.sort((a, b) => a[0] - b[0]).map(x => x[1]);
    if (f.en === "page_view" && own(f, "dt")) params.page_title = f.dt;
    const lists = (params.items || []).map(i => i.item_list_name);
    if (lists.length && lists.every(Boolean) && !own(params, "item_list_name")) params.item_list_name = lists[0];
    const user = {};
    Object.keys(f).forEach(k => { if (k.startsWith("up.")) user[k.slice(3)] = f[k]; });
    if (own(f, "uid")) user.user_id = f.uid;
    if (Object.keys(user).length) params.user_properties = user;
    const state = i => gcs.length < 4 ? "unknown" : gcs[i] === "1" ? "granted" : "denied";
    return { en: f.en, params, consent: state(3), tid: own(f, "tid") ? f.tid : null, ads: state(2) };
  }
  function metaOf(query, body) {
    const form = {};
    if (/form-data; name=/.test(body)) for (const m of body.matchAll(/form-data; name="([^"]+)"\r?\n\r?\n([\s\S]*?)\r?\n--/g)) form[m[1]] = m[2]; else Object.assign(form, fieldsOf(body));
    const q = Object.assign(fieldsOf(query), form), params = {}, user = {};
    if (!own(q, "ev")) return null;
    Object.keys(q).forEach(k => { if (/^cd\[.+\]$/.test(k)) params[k.slice(3, -1)] = q[k]; else if (/^ud\[.+\]$/.test(k) && !/^[0-9a-f]{64}$/i.test(q[k])) user[k.slice(3, -1)] = q[k]; });
    if (Object.keys(user).length) params.user_data = user;
    return [q.dl, { event_name: q.ev, event_id: own(q, "eid") ? q.eid : null, params, consent: "unknown", id: own(q, "id") ? q.id : null }];
  }
  function urlOf(text) {
    const m = typeof text === "string" ? /^(https?):\/\/([^/?#]*)([^?#]*)(?:\?([^#]*))?/i.exec(text) : null;
    return m && [m[2].split("@").pop().split(":")[0].toLowerCase(), m[3] || "/", m[4] || ""];
  }
  function timeOf(text) {
    const m = typeof text === "string" ? /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:?\d\d)?$/.exec(text) : null;
    if (!m) return null;
    const [y, mo, d, h, mi, s] = m.slice(1, 7).map(Number), date = new Date(0);
    date.setUTCFullYear(y, mo - 1, d);
    if (y < 1 || date.getUTCMonth() !== mo - 1 || date.getUTCDate() !== d || h > 23 || mi > 59 || s > 59) return null;
    let ms = date.getTime() + ((h * 60 + mi) * 60 + s) * 1000 + Number(((m[7] || "") + "000").slice(0, 3));
    if (m[8] && m[8] !== "Z") { const z = m[8].slice(1).replace(":", ""); ms -= (m[8][0] === "+" ? 1 : -1) * (Number(z.slice(0, 2)) * 60 + Number(z.slice(2))) * 60000; }
    return ms;
  }
  function bodyOf(request) {
    const post = request.postData;
    if (!isObj(post)) return "";
    if (typeof post.text === "string" && post.text) return post.text;
    return (Array.isArray(post.params) ? post.params : []).filter(p => isObj(p) && typeof p.name === "string" && typeof p.value === "string").map(p => `${p.name}=${p.value}`).join("&");
  }
  const unquote = s => s.replace(/(%[0-9a-f]{2})+/gi, m => { try { return decodeURIComponent(m); } catch (e) { return new URLSearchParams("x=" + m).get("x"); } });

  function read(har, plan) {
    const entries = isObj(har) && isObj(har.log) ? har.log.entries : null, found = [];
    if (!Array.isArray(entries)) throw new NotHar("That is not a HAR file.");
    entries.forEach(e => {
      const request = isObj(e) && isObj(e.request) ? e.request : null, url = request && urlOf(request.url);
      if (!url) return;
      const [host, path, query] = url, ga4 = path.endsWith("/g/collect"), meta = /(^|\.)facebook\.com$/.test(host) && path.replace(/\/+$/, "") === "/tr";
      if (!ga4 && !meta) return;
      const body = bodyOf(request), blocked = isObj(e.response) && String(e.response._error || "").includes("ERR_BLOCKED"), at = timeOf(e.startedDateTime);
      if (ga4) {
        const shared = fieldsOf(query), lines = linesOf(body).map(fieldsOf);
        (lines.length ? lines : [{}]).map(l => Object.assign({}, shared, l)).filter(f => own(f, "en")).forEach(f => found.push({ vendor: "ga4", at, dl: f.dl, title: f.dt || "", blocked, row: hitOf(f) }));
      } else { const m = metaOf(query, body); if (m) found.push({ vendor: "meta", at, dl: m[0], title: "", blocked, row: m[1] }); }
      if (found.length > MAX_EVENTS) throw new NotHar(`That recording has more than ${MAX_EVENTS} events. Record a shorter visit.`);
    });
    if (!found.length) throw new NotHar("There are no GA4 or Meta requests in that file.");
    let last = (found.find(f => f.at !== null) || { at: 0 }).at, site = null;
    found.forEach(f => { last = f.at = f.at === null ? last : f.at; });
    found.sort((a, b) => a.at - b.at);
    const steps = new Map(), first = found[0].at;
    found.forEach(f => {
      const page = urlOf(f.dl), name = page ? T.redact(unquote(page[1]), plan) : "Unknown page";
      site = site || (page && page[0]);
      if (!steps.has(name)) steps.set(name, { step: name, page: page ? page[0] : "", title: "", dataLayer: [], hits: [], pixel: [], blocked: [], start: f.at - first, end: 0, query: {} });
      const s = steps.get(name), t = f.at - first - s.start;
      s.title = s.title || f.title;
      if (page) Object.assign(s.query, fieldsOf(page[2]));
      s.end = t;
      if (f.blocked) s.blocked.push({ event: f.row.en || f.row.event_name, vendor: f.vendor, t, reason: "blocked" }); else s[f.vendor === "ga4" ? "hits" : "pixel"].push(Object.assign({}, f.row, { t }));
    });
    return { site: site || "Unknown site", at: first, steps: [...steps.values()] };
  }

  const cents = v => typeof v === "number" || (typeof v === "string" && /^-?[0-9]{1,12}(\.[0-9]+)?$/.test(v)) ? Math.floor(Number(v) * 100 + .5) : null;
  const flat = (o, prefix) => Array.isArray(o) ? o.flatMap((v, i) => flat(v, `${prefix}[${i}]`)) : isObj(o) ? Object.keys(o).flatMap(k => flat(o[k], prefix ? `${prefix}.${k}` : k)) : [[prefix, o]];
  const sorted = o => Array.isArray(o) ? o.map(sorted) : isObj(o) ? Object.keys(o).sort().map(k => [k, sorted(o[k])]) : o;
  function check(cap, plan) {
    const out = new Map(), order = cap.steps.map(s => s.step), key = f => JSON.stringify([f.rule, f.step, f.event, f.title]), keep = f => { if (!out.has(key(f))) out.set(key(f), f); }, hide = v => T.redact(v, plan);
    const add = (rule, severity, step, event, title, detail, fix, evidence) => keep({ rule, severity, step, event: hide(event), title: hide(title), detail: hide(detail), fix: hide(fix), evidence: hide(evidence || {}) });
    const properties = [...new Set(cap.steps.flatMap(s => s.hits.map(h => h.tid || "")))];
    const reports = (properties.length ? properties : [""]).map(tid => T.audit({ steps: cap.steps.map(s => {
      const mine = s.hits.filter(h => (h.tid || "") === tid), rows = mine.map(h => Object.assign({}, h.params, { event: h.en }));
      return { step: s.step, dataLayer: rows, pushed: rows, hits: mine.map(h => ({ en: h.en, params: h.params, consent: "granted" })) };
    }) }, plan).findings);
    const missing = reports.map(r => new Set(r.filter(f => f.rule === "missing_event").map(f => JSON.stringify([f.step, f.event]))));
    reports.flat().forEach(f => {
      if (f.rule === "unplanned_param" || (f.rule === "missing_event" && !missing.every(m => m.has(JSON.stringify([f.step, f.event]))))) return;
      const { id, ...rest } = f;
      keep(rest);
    });
    const flow = cap.steps.flatMap(s => [...s.hits.map(r => ["ga4", r]), ...s.pixel.map(r => ["meta", r])].map(([v, r]) => ({ at: s.start + r.t, v, step: s.step, r }))).sort((a, b) => a.at - b.at);
    const ga4 = flow.filter(x => x.v === "ga4"), meta = flow.filter(x => x.v === "meta");
    cap.steps.forEach(s => Object.keys(s.query).forEach(k => {
      if (T.isPii(k, s.query[k], plan) && (s.hits.length || s.pixel.length)) add("pii", "critical", s.step, s.hits.length ? s.hits[0].en : s.pixel[0].event_name, `personal data in the address of ${s.step}`,
        "Every tag sends the page address along, so whatever is in it reaches GA4 and Meta.", `Take '${k}' out of the address, or remove it before the tags read page_location.`, { param: k, value: T.mask(s.query[k]) });
    }));
    meta.forEach(({ step, r }) => flat(r.params, "").forEach(([k, v]) => {
      if (T.isPii(k, v, plan)) add("pii", "critical", step, r.event_name, `personal data in Meta '${r.event_name}'.${k}`, "Meta accepts contact details only in hashed form, and never in event parameters.", `Remove '${k}' from the ${r.event_name} event.`, { param: k, value: T.mask(v) });
    }));
    if (ga4.length && ga4.every(x => x.r.consent === "unknown")) add("consent_signal", "high", ga4[0].step, ga4[0].r.en, "GA4 hits carry no consent state",
      "None of the hits say whether the visitor agreed. Google needs that signal for visitors in the EEA and the UK.", "Turn on consent mode: set defaults before the tags load, then update them when the visitor answers.");
    const known = ga4.filter(x => x.r.ads !== "unknown");
    meta.forEach(({ at, step, r }) => {
      const before = known.filter(x => x.at <= at).pop(), after = known.find(x => x.at > at);
      if (before && after && before.r.ads === "denied" && after.r.ads === "denied") add("meta_consent", "critical", step, r.event_name, `Meta ${r.event_name} sent while ad consent was denied`,
        `GA4 reported ad_storage as denied just before and just after the pixel sent ${r.event_name}.`, "Make the Meta base tag wait for ad_storage.");
    });
    const seen = new Map();
    ga4.forEach(({ at, step, r }) => {
      if (own(plan.events, r.en) && plan.events[r.en].once_per) return;
      const same = JSON.stringify([step, r.en, r.tid, sorted(r.params)]);
      if (seen.has(same) && at - seen.get(same) < 1000) add("repeat_hit", "high", step, r.en, `'${r.en}' is sent twice within a second`, `Two identical hits went to ${r.tid || "the same property"}, so GA4 counts the event twice.`,
        "Look for a second Google tag on the page, or a trigger that fires twice.", { params: r.params });
      seen.set(same, at);
    });
    meta.forEach(({ step, r }) => { if (STANDARD.includes(r.event_name) && !r.event_id) add("meta_event_id", r.event_name === "Purchase" ? "high" : "medium", step, r.event_name, `Meta ${r.event_name} has no event ID`,
      "If your server sends this event too, Meta can't tell that both are the same and counts two.", `Pass the same eventID from the browser and the server with ${r.event_name}.`, { pixel: r.id }); });
    const get = (o, k) => own(o, k) ? o[k] : null, sales = new Map(ga4.filter(x => x.r.en === "purchase").map(x => [JSON.stringify(["transaction_id", "value", "currency"].map(k => get(x.r.params, k))), x])), pixel = meta.filter(x => x.r.event_name === "Purchase");
    if (sales.size === 1 && pixel.length === 1) {
      const { step, r } = [...sales.values()][0], p = pixel[0].r.params, a = cents(get(r.params, "value")), b = cents(get(p, "value")), ca = get(r.params, "currency"), cb = get(p, "currency");
      const money = c => `${c < 0 ? "-" : ""}${Math.floor(Math.abs(c) / 100)}.${String(Math.abs(c) % 100).padStart(2, "0")}`;
      if (a !== null && b !== null && a !== b && (ca === null || cb === null || ca === cb)) add("value_mismatch", "high", step, "purchase", `GA4 got ${money(a)} for the order, Meta got ${money(b)}`, "The two tools will report different revenue for the same purchase.",
        "Read both values from the same data layer variable, with the same rule for tax and shipping.", { ga4: r.params.value, meta: p.value });
    }
    cap.steps.forEach(s => s.blocked.forEach(b => add("blocked", "low", s.step, b.event, `'${b.event}' was blocked in this browser`, "An ad blocker or a browser setting stopped the request, so this visit is not complete.", "Record again with blockers off.")));
    const findings = [...out.values()].sort((a, b) => SEV.indexOf(a.severity) - SEV.indexOf(b.severity) || order.indexOf(a.step) - order.indexOf(b.step) || (a.rule < b.rule ? -1 : a.rule > b.rule ? 1 : 0)).map((f, i) => Object.assign({ id: "F-" + String(i + 1).padStart(2, "0") }, f));
    return { findings, counts: T.countOf(findings), health: T.health(T.countOf(findings)) };
  }
  /* a first tracking plan from what a visit sent, the same way plans.py drafts one */
  const NAME = /^[A-Za-z][A-Za-z0-9_]{0,39}$/, EVENT = /^[a-z][a-z0-9_]{0,39}$/, AUTOMATIC = ["scroll", "user_engagement", "session_start", "first_visit", "click", "file_download", "form_start", "form_submit", "video_start", "video_progress", "video_complete", "view_search_results"];
  const pagePattern = s => s.split("/").map(p => (p.match(/[0-9]/g) || []).length >= 3 ? "*" : p).join("/");
  const kindOf = vs => vs.every(v => Array.isArray(v) && v.length) ? "items" : vs.every(v => typeof v === "number") ? "number" : vs.every(v => typeof v === "string" && v) ? vs.every(v => /^[A-Z]{3}$/.test(v)) ? "currency" : "string" : null;
  function learn(steps, base) {
    const seen = new Map(), events = {}, extra = new Set(), personal = new Set(), itemRows = [], keysOf = rows => [...new Set(rows.flatMap(r => Object.keys(r)))];
    steps.forEach(s => s.events.forEach(e => {
      if (typeof e.event !== "string" || !EVENT.test(e.event) || AUTOMATIC.includes(e.event)) return;
      if (!seen.has(e.event)) seen.set(e.event, { steps: [], rows: [] });
      const x = seen.get(e.event), page = pagePattern(s.step), { event, ...row } = e;
      if (!x.steps.includes(page)) x.steps.push(page);
      x.rows.push(row);
    }));
    [...seen].slice(0, 200).forEach(([name, x]) => {
      const params = {};
      keysOf(x.rows).forEach(p => {
        const vs = x.rows.filter(r => own(r, p)).map(r => r[p]);
        if (vs.some(v => T.isPii(p, v, base))) return personal.add(p);
        if (!NAME.test(p) || p === "consent" || p === "user_properties") return;
        const kind = kindOf(vs);
        if (kind && vs.length === x.rows.length && Object.keys(params).length < 50) params[p] = kind; else extra.add(p);
        if (kind === "items") vs.forEach(v => itemRows.push(...v.filter(isObj)));
      });
      events[name] = Object.assign({ steps: x.steps.slice(0, 100), params }, own(params, "transaction_id") ? { once_per: "transaction_id" } : {});
    });
    const items = {};
    keysOf(itemRows).forEach(p => { const vs = itemRows.filter(r => own(r, p)).map(r => r[p]), kind = kindOf(vs); if (NAME.test(p) && kind && kind !== "items" && vs.length === itemRows.length) items[p] = kind; });
    const money = [...seen.values()].flatMap(x => x.rows).map(r => r.currency).filter(c => typeof c === "string" && /^[A-Z]{3}$/.test(c)), often = c => money.filter(m => m === c).length;
    return { plan: { currency: [...new Set(money)].sort().reduce((a, c) => a === null || often(c) > often(a) ? c : a, null) || base.currency, items_required: items, events, allowed_extra_params: [...extra].sort(), pii_param_names: base.pii_param_names.slice(), pii_patterns: base.pii_patterns },
      left_out: [...personal].sort(), hits: [...seen.values()].reduce((a, x) => a + x.rows.length, 0) };
  }
  function draft(cap, base) {
    const out = learn(cap.steps.map(s => ({ step: s.step, events: s.hits.map(h => Object.assign({ event: h.en }, h.params)) })), base);
    if (!Object.keys(out.plan.events).length) throw new NotHar("There are no GA4 events in that recording.");
    return Object.assign({ site: cap.site }, out);
  }
  /* what changed between two plans, one line each, as plans.py says it */
  const KIND = { string: "text", number: "a number", currency: "a three-letter currency code", items: "a list with at least one item" };
  function planDiff(a, b) {
    const A = a.events, B = b.events, out = [];
    Object.keys(B).forEach(n => {
      if (!own(A, n)) return out.push(`${n} added`);
      const o = A[n], w = B[n], P = Object.keys(w.params);
      P.filter(p => !own(o.params, p)).forEach(p => out.push(`${n}: ${p} added`));
      P.filter(p => own(o.params, p) && o.params[p] !== w.params[p]).forEach(p => out.push(`${n}: ${p} is now ${KIND[w.params[p]]}`));
      Object.keys(o.params).filter(p => !own(w.params, p)).forEach(p => out.push(`${n}: ${p} removed`));
      w.steps.filter(s => !o.steps.includes(s)).forEach(s => out.push(`${n}: expected on ${s}`));
      o.steps.filter(s => !w.steps.includes(s)).forEach(s => out.push(`${n}: no longer expected on ${s}`));
      if ((o.once_per || null) !== (w.once_per || null)) out.push(w.once_per ? `${n}: once per ${w.once_per}` : `${n}: may repeat`);
    });
    Object.keys(A).filter(n => !own(B, n)).forEach(n => out.push(`${n} removed`));
    const has = (o, p) => Array.isArray(o) ? o.includes(p) : own(o, p), keys = o => Array.isArray(o) ? o : Object.keys(o);
    [["items_required", "items"], ["allowed_extra_params", "allowed extras"], ["pii_param_names", "personal data"]].forEach(([k, l]) => { keys(b[k]).filter(p => !has(a[k], p)).forEach(p => out.push(`${l}: ${p} added`)); keys(a[k]).filter(p => !has(b[k], p)).forEach(p => out.push(`${l}: ${p} removed`)); });
    if (a.currency !== b.currency) out.push(`currency: ${b.currency}`);
    return out;
  }
  const api = { read, check, learn, draft, planDiff, NotHar };
  if (typeof module === "object" && module.exports) module.exports = api; else root.TallyHar = api;
})(typeof globalThis === "object" ? globalThis : this, typeof module === "object" && module.exports ? require("./engine.js") : globalThis.Tally);
