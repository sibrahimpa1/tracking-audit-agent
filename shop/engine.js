/* Tally engine for the browser: the same rules as simulate.py, containers.py, consent.py, audit.py,
   capi.py, gtm.py and preview.py. tests/test_engine.py runs both on the same input and compares.
   The demo shop uses it as its tag manager; the app uses it to replay sessions through drafts. */
(function (root) {
  "use strict";
  const GOOGLE_TAG = "googtag", GA4_EVENT = "gaawe", HTML = "html", CONSENT_DEFAULT = "cvt_consent_default", ALL_PAGES = "2147479553";
  const BUILT_IN = { "2147479553": "gtm.js", "2147479572": "gtm.init_consent", "2147479573": "gtm.init" };
  const TRIGGER_EVENTS = { PAGEVIEW: "gtm.js", DOM_READY: "gtm.dom", WINDOW_LOADED: "gtm.load" };
  const ECOMMERCE = ["currency", "value", "items", "transaction_id", "tax", "shipping", "coupon", "shipping_tier", "payment_type", "item_list_name", "item_list_id"];
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const get = (o, k) => (o && has(o, k) ? o[k] : undefined);
  const copy = o => JSON.parse(JSON.stringify(o));
  const isObj = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const repr = s => { s = String(s); const q = s.includes("'") && !s.includes('"') ? '"' : "'"; return q + s.replace(/\\/g, "\\\\").replace(q === "'" ? /'/g : /$^/, "\\'") + q; };

  /* ---------------------------------------------------------------- the container */
  const param = (tag, key) => { const p = (tag.parameter || []).find(x => x.key === key); return p ? p.value : undefined; };
  const rowOf = r => Object.fromEntries((r.map || []).map(x => [x.key, x.value]));
  const table = (tag, key) => { const t = (tag.parameter || []).find(x => x.key === key); return ((t && t.list) || []).map(rowOf); };
  function triggerEvent(t) {
    if (has(TRIGGER_EVENTS, t.type)) return TRIGGER_EVENTS[t.type];
    if (t.type !== "CUSTOM_EVENT") return null;
    for (const f of t.customEventFilter || []) {
      const v = rowOf({ map: f.parameter });
      if (f.type === "EQUALS" && v.arg0 === "{{_event}}") return v.arg1;
    }
    return null;
  }
  const statusOf = t => (t.consentSettings || {}).consentStatus;
  function needs(tag) {
    const status = statusOf(tag) || "NOT_SET";
    if (status === "NEEDED") return ((tag.consentSettings.consentType || {}).list || []).map(x => x.value);
    return status === "NOT_SET" && (tag.type === GOOGLE_TAG || tag.type === GA4_EVENT) ? ["analytics_storage"] : [];
  }
  function defaults(cv, region, gpc) {
    let state = { analytics_storage: "granted", ad_storage: "granted" };
    const tag = (cv.tag || []).find(t => t.type === CONSENT_DEFAULT && !t.paused);
    if (tag) {
      const rows = Object.fromEntries(table(tag, "defaults").map(r => [r.region, r])), row = get(rows, region) || get(rows, "*") || {};
      state = { analytics_storage: row.analytics_storage || "denied", ad_storage: row.ad_storage || "denied" };
      if (gpc && param(tag, "honourGpc") === "true") state.ad_storage = "denied";
    }
    return state;
  }
  const text = v => typeof v === "string" ? v : v === null || v === undefined ? "" : JSON.stringify(v);
  function value(template, model, variables) {
    template = template || "";
    const whole = /^\{\{([^{}]+)\}\}$/.exec(template);
    if (whole && has(variables, whole[1])) { const v = get(model, variables[whole[1]]); return v === undefined ? null : v; }
    return template.replace(/\{\{([^{}]+)\}\}/g, (m, n) => has(variables, n) ? text(get(model, variables[n])) : m);
  }

  /* One page, fed event by event. The demo shop drives it live, runPage drives it from a recording. */
  function createPage(cv, opts) {
    const triggers = {}, variables = {}, fired = new Set(), model = {};
    (cv.trigger || []).forEach(t => { triggers[t.triggerId] = triggerEvent(t); });
    Object.assign(triggers, BUILT_IN);
    (cv.variable || []).forEach(v => { if (v.type === "v") variables[v.name] = param(v, "name"); });
    const tags = (cv.tag || []).filter(t => !t.paused && [GOOGLE_TAG, GA4_EVENT, HTML].includes(t.type));
    let state = defaults(cv, opts.region || "EEA", opts.gpc), pixelOn = false, pushes = 0;
    const out = { hits: [], pixel: [], blocked: [], consent: [] };
    out.state = () => state;
    out.push = function (p, t) {
      const i = pushes++, ev = p.event;
      if (isObj(p.consent) && String(ev).startsWith("consent_")) state = Object.assign({}, state, p.consent);
      out.consent.push(Object.assign({}, state));
      for (const k in p) if (k !== "event") model[k] = p[k];
      if (!ev) return;
      for (const tag of tags) {
        if (!(tag.firingTriggerId || []).some(x => triggers[x] === ev)) continue;
        if (tag.tagFiringOption === "ONCE_PER_LOAD" && fired.has(tag.tagId)) continue;
        const name = tag.type === GOOGLE_TAG ? "page_view" : value(param(tag, "eventName"), Object.assign({}, model, { event: ev }), variables);
        if (needs(tag).some(c => state[c] !== "granted")) {
          if (tag.type !== HTML) out.blocked.push({ event: name, vendor: "ga4", push: i, reason: "consent", tag: tag.name });
          continue;
        }
        fired.add(tag.tagId);
        if (tag.type === HTML) { pixelOn = pixelOn || (param(tag, "html") || "").includes("fbq"); continue; }
        const params = tag.type === GOOGLE_TAG ? { page_title: opts.title || "" } : {};
        if (param(tag, "sendEcommerceData") === "true") ECOMMERCE.forEach(k => { if (has(p, k)) params[k] = p[k]; });
        table(tag, "eventSettingsTable").forEach(r => { params[r.parameter] = value(r.parameterValue, model, variables); });
        out.hits.push({ en: name, params, consent: state.analytics_storage, page: opts.page, push: i, tag: tag.name, t: t || 0 });
      }
    };
    out.call = function (c, t) {
      if (pixelOn) out.pixel.push({ event_name: c.event_name, event_id: c.event_id, params: c.params, consent: state.ad_storage, page: opts.page, push: pushes - 1, t: t || 0 });
      else out.blocked.push({ event: c.event_name, vendor: "meta", push: pushes - 1, reason: "consent" });
    };
    return out;
  }
  function runPage(cv, page, region, gpc) {
    const run = createPage(cv, { region, gpc, page: page.page, title: page.title }), calls = page.calls || [], times = page.times || [];
    const send = at => calls.forEach(c => { if (c.at === at) run.call(c, c.t); });
    send(0);
    page.dataLayer.forEach((p, i) => { run.push(p, times[i]); send(i + 1); });
    return { hits: run.hits, pixel: run.pixel, blocked: run.blocked, consent: run.consent };
  }
  const simulate = (container, capture) => Object.assign({}, capture, { steps: capture.steps.map(s =>
    Object.assign({}, s, runPage(container.containerVersion, s, capture.region || "EEA", capture.gpc || false))) });
  const received = capture => Object.assign({}, capture, { steps: capture.steps.map(s =>
    Object.assign({}, s, { pushed: s.dataLayer, dataLayer: s.hits.map(h => Object.assign({}, h.params, { event: h.en })) })) });
  const strings = o => typeof o === "string" ? [o] : o && typeof o === "object" ? Object.values(o).flatMap(strings) : [];
  /* triggers and variables something in the container needs, exceptions and trigger groups included */
  function inUse(cv) {
    const tags = cv.tag || [], triggers = cv.trigger || [], ids = new Set(tags.flatMap(t => [...(t.firingTriggerId || []), ...(t.blockingTriggerId || [])]));
    triggers.filter(t => t.type === "TRIGGER_GROUP" && ids.has(t.triggerId)).forEach(t => (t.parameter || []).forEach(p => (p.list || []).forEach(x => { if (x.type === "TRIGGER_REFERENCE") ids.add(x.value); })));
    const todo = [tags, triggers.filter(t => ids.has(t.triggerId)), cv.zone || [], cv.transformation || []], byName = new Map((cv.variable || []).map(v => [v.name, v])), used = new Set();
    while (todo.length) strings(todo.pop()).forEach(s => { for (const m of s.matchAll(/\{\{([^{}]+)\}\}/g)) if (byName.has(m[1]) && !used.has(m[1])) { used.add(m[1]); todo.push(byName.get(m[1]).parameter || []); } });
    return [ids, used];
  }
  function unsupported(container) {
    const cv = container.containerVersion, out = [];
    (cv.tag || []).forEach(t => {
      if (![GOOGLE_TAG, GA4_EVENT, HTML, CONSENT_DEFAULT].includes(t.type)) out.push(`tag ${t.name} (${t.type})`);
      if ((t.blockingTriggerId || []).length) out.push(`exceptions on ${t.name}`);
    });
    (cv.trigger || []).forEach(t => {
      if (triggerEvent(t) === null) out.push(`trigger ${t.name} (${t.type})`);
      else if ((t.filter || []).length) out.push(`conditions on ${t.name}`);
    });
    return out;
  }

  /* ---------------------------------------------------------------- drafts */
  const EVENT = /^[A-Za-z][A-Za-z0-9_.]{0,39}$/;
  class BadEdit extends Error {}
  const T = (v, key, type) => ({ type: type || "TEMPLATE", key, value: v });
  const find = (items, key, id) => { const x = items.find(i => i[key] === id); if (!x) throw new BadEdit(`the container has no ${key.slice(0, -2)} ${repr(id)}`); return x; };
  const nextId = (items, key) => String(Math.max(0, ...items.map(i => String(i[key])).filter(s => /^\d+$/.test(s)).map(Number)) + 1);
  const equals = event => [{ type: "EQUALS", parameter: [T("{{_event}}", "arg0"), T(event, "arg1")] }];
  function triggerFor(cv, event) {
    let t = cv.trigger.find(x => triggerEvent(x) === event);
    if (!t) { t = { triggerId: nextId(cv.trigger, "triggerId"), name: `CE - ${event}`, type: "CUSTOM_EVENT", customEventFilter: equals(event) }; cv.trigger.push(t); }
    return t.triggerId;
  }
  function defaultsTag(cv) {
    let t = cv.tag.find(x => x.type === CONSENT_DEFAULT);
    if (!t) {
      t = { tagId: nextId(cv.tag, "tagId"), name: "Consent defaults", type: CONSENT_DEFAULT, parameter: [{ type: "LIST", key: "defaults", list: [] }, T("false", "honourGpc")], firingTriggerId: ["2147479572"] };
      cv.tag.push(t);
    }
    return t;
  }
  function apply(container, edits) {
    const out = copy(container), cv = out.containerVersion;
    ["tag", "trigger", "variable"].forEach(k => { cv[k] = cv[k] || []; });
    for (const e of edits) {
      if (e.do === "pause" || e.do === "resume") {
        const t = find(cv.tag, "tagId", e.tag);
        delete t.paused;
        if (e.do === "pause") t.paused = true;
      } else if (e.do === "listen") {
        const t = find(cv.trigger, "triggerId", e.trigger);
        if (t.type !== "CUSTOM_EVENT" || !EVENT.test(e.event)) throw new BadEdit("only a custom-event trigger can listen for an event name");
        t.customEventFilter = equals(e.event);
      } else if (e.do === "wait") {
        const t = find(cv.tag, "tagId", e.tag);
        t.consentSettings = { consentStatus: "NEEDED", consentType: { type: "LIST", list: [{ type: "TEMPLATE", value: t.type === HTML ? "ad_storage" : "analytics_storage" }] } };
        if ((t.firingTriggerId || []).includes(ALL_PAGES)) {
          const again = triggerFor(cv, "consent_update");
          if (!t.firingTriggerId.includes(again)) t.firingTriggerId.push(again);
          t.tagFiringOption = "ONCE_PER_LOAD";
        }
      } else if (e.do === "unmap") {
        const t = find(cv.tag, "tagId", e.tag), p = (t.parameter || []).find(x => x.key === "eventSettingsTable");
        const keep = ((p && p.list) || []).filter(r => rowOf(r).parameter !== e.param);
        if (!p || keep.length === p.list.length) throw new BadEdit(`${t.name} doesn't send ${repr(e.param)}`);
        p.list = keep;
      } else if (e.do === "send") {
        if (!EVENT.test(e.event)) throw new BadEdit("that is not an event name");
        const id = nextId(cv.tag, "tagId");
        cv.tag.push({ tagId: id, name: `GA4 - ${e.event}`, type: GA4_EVENT, parameter: [T(e.event, "eventName"), T("true", "sendEcommerceData", "BOOLEAN")],
          firingTriggerId: [triggerFor(cv, e.event)], consentSettings: { consentStatus: "NOT_SET" } });
      } else if (e.do === "default") {
        if (![e.analytics_storage, e.ad_storage].every(x => x === "granted" || x === "denied") || typeof e.region !== "string") throw new BadEdit("a consent default is granted or denied, for a region");
        const rows = defaultsTag(cv).parameter.find(p => p.key === "defaults").list;
        const row = { type: "MAP", map: [T(e.region, "region"), T(e.analytics_storage, "analytics_storage"), T(e.ad_storage, "ad_storage")] };
        const at = rows.findIndex(r => r.map[0].value === e.region);
        if (at < 0) rows.push(row); else rows[at] = row;
      } else if (e.do === "gpc") {
        defaultsTag(cv).parameter.find(p => p.key === "honourGpc").value = e.on ? "true" : "false";
      } else if (e.do === "tidy") {
        const [ids, names] = inUse(cv);
        cv.trigger = cv.trigger.filter(t => ids.has(t.triggerId));
        cv.variable = cv.variable.filter(v => names.has(v.name));
      } else throw new BadEdit(`unknown edit ${repr(e.do)}`);
    }
    return out;
  }
  function diff(a, b) {
    const A = a.containerVersion, B = b.containerVersion, out = [], names = {};
    [...(A.trigger || []), ...(B.trigger || [])].forEach(t => { names[t.triggerId] = t.name; });
    Object.assign(names, BUILT_IN, { [ALL_PAGES]: "All Pages" });
    const about = t => ({
      paused: t.paused ? "yes" : "no", "fires on": (t.firingTriggerId || []).map(i => names[i] || i).join(", "), consent: statusOf(t) || "NOT_SET", event: param(t, "eventName") || "",
      sends: [...table(t, "eventSettingsTable").map(r => `${r.parameter} = ${r.parameterValue}`), ...table(t, "defaults").map(r => `${r.region}: analytics ${r.analytics_storage}, ads ${r.ad_storage}`)].join("; "),
      "Global Privacy Control": param(t, "honourGpc") || "", html: param(t, "html") || ""
    });
    [["tag", "tagId", about], ["trigger", "triggerId", t => ({ "listens for": triggerEvent(t) || t.type })], ["variable", "variableId", v => ({ reads: param(v, "name") || "" })]].forEach(([kind, key, view]) => {
      const old = new Map((A[kind] || []).map(x => [x[key], x])), now = new Map((B[kind] || []).map(x => [x[key], x]));
      const line = (x, change) => ({ kind, name: x.name, change, field: "", from: "", to: "" });
      now.forEach((x, i) => {
        if (!old.has(i)) return out.push(line(x, "added"));
        const w = view(old.get(i)), n = view(x);
        Object.keys(n).forEach(f => { if (w[f] !== n[f]) out.push({ kind, name: x.name, change: "changed", field: f, from: w[f], to: n[f] }); });
      });
      old.forEach((x, i) => { if (!now.has(i)) out.push(line(x, "removed")); });
    });
    return out;
  }

  /* ---------------------------------------------------------------- consent by region */
  const NEEDS = { ga4: "analytics_storage", meta: "ad_storage" };
  function allowed(policy, vendor, answer, gpc) {
    const state = answer[NEEDS[vendor]];
    if (policy === "opt-in") return state === "granted";
    return !(state === "denied" || (state === undefined && policy === "opt-out" && gpc && vendor === "meta"));
  }
  function judge(session, policy) {
    const out = { ga4: { sent: 0, leaks: [], losses: [] }, meta: { sent: 0, leaks: [], losses: [] } }, gpc = session.gpc || false;
    session.steps.forEach(s => {
      const answers = [{}];
      let now = {};
      s.dataLayer.forEach(p => { if (String(p.event || "").startsWith("consent_") && isObj(p.consent)) now = Object.assign({}, now, p.consent); answers.push(now); });
      const sent = [...s.hits.map(h => ["ga4", h.en, h.push]), ...s.pixel.map(x => ["meta", x.event_name, x.push])];
      sent.forEach(([vendor, event, push]) => { out[vendor].sent++; if (!allowed(policy, vendor, answers[push + 1], gpc)) out[vendor].leaks.push({ step: s.step, event }); });
      const fired = new Set(sent.map(x => x[0] + ":" + x[1]));
      (s.blocked || []).forEach(b => {
        const L = out[b.vendor].losses;
        if (!fired.has(b.vendor + ":" + b.event) && allowed(policy, b.vendor, answers[b.push + 1], gpc) && !L.some(x => x.step === s.step && x.event === b.event)) L.push({ step: s.step, event: b.event });
      });
    });
    return out;
  }

  /* ---------------------------------------------------------------- the plan rules */
  const SEVERITIES = ["critical", "high", "medium", "low"], PENALTY = { critical: 15, high: 8, medium: 4, low: 1 };
  const KINDS = { string: "text", number: "a number", currency: "a three-letter currency code", items: "a list with at least one item" };
  const kindOf = v => v === null || v === undefined ? "empty" : typeof v === "boolean" ? "true/false" : typeof v === "string" ? (v ? "text" : "empty text") : Array.isArray(v) ? (v.length ? "a list" : "an empty list") : typeof v === "object" ? "an object" : "a number";
  const typeOk = (v, k) => k === "string" ? typeof v === "string" && v !== "" : k === "number" ? typeof v === "number" : k === "currency" ? typeof v === "string" && /^[A-Z]{3}$/.test(v) : k === "items" ? Array.isArray(v) && v.length > 0 : true;
  const events = pushes => pushes.filter(p => isObj(p) && typeof p.event === "string" && p.event && !/^(consent_|gtm\.)/.test(p.event));
  const health = counts => Math.round(100 * Math.exp(-SEVERITIES.reduce((a, s) => a + PENALTY[s] * counts[s], 0) / 100));
  const countOf = found => Object.fromEntries(SEVERITIES.map(s => [s, found.filter(f => f.severity === s).length]));
  function flatten(o, prefix, out) {
    if (Array.isArray(o)) o.forEach((v, i) => flatten(v, `${prefix}[${i}]`, out));
    else if (isObj(o)) Object.keys(o).forEach(k => flatten(o[k], prefix ? `${prefix}.${k}` : k, out));
    else out.push([prefix, o]);
    return out;
  }
  const unquote = s => s.replace(/(%[0-9a-f]{2})+/gi, m => { try { return decodeURIComponent(m); } catch (e) { return m; } });
  const INTL = /\+\d[\d\s().-]{6,}\d/, LOCAL = /^\(?\d[\d().-]*\s[\d\s().-]*\d$/;
  const localPhone = v => { const n = (v.match(/\d/g) || []).length; return LOCAL.test(v.trim()) && n >= 8 && n <= 15; };
  function isPii(name, v, plan) {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return false;
    if (plan.pii_param_names.includes(name.replace(/\[\d+\]$/, "").split(".").pop().toLowerCase())) return true;
    return typeof v === "string" && (new RegExp(plan.pii_patterns.email).test(unquote(v)) || INTL.test(v) || localPhone(v));
  }
  function mask(v) { v = unquote(String(v)); const m = /^(.)[^@]*(@.)/.exec(v); return m ? `${m[1]}***${m[2]}***` : `${v.slice(0, 1)}***`; }
  function redact(o, plan, key) {
    if (Array.isArray(o)) return o.map(v => redact(v, plan, key));
    if (isObj(o)) return Object.fromEntries(Object.keys(o).map(k => [k, redact(o[k], plan, k)]));
    if (!isPii(key || "", o, plan)) return o;
    if (typeof o === "string" && !plan.pii_param_names.includes((key || "").toLowerCase()) && !LOCAL.test(o.trim()))
      return unquote(o).replace(new RegExp(plan.pii_patterns.email, "g"), m => mask(m)).replace(new RegExp(INTL.source, "g"), "+***");
    return mask(o);
  }
  /* a plan made for page addresses can use * for one part */
  function onStep(name, steps) { const parts = name.split("/"); return steps.some(s => s === name || (s.includes("*") && s.split("/").length === parts.length && s.split("/").every((a, i) => a === "*" || a === parts[i]))); }
  function audit(capture, plan) {
    const found = [], expected = plan.events, names = Object.keys(expected), seenTx = new Map(), seenHits = new Map();
    const add = (rule, severity, step, event, title, detail, fix, evidence) => found.push({ rule, severity, step, event, title, detail, fix, evidence: evidence || {} });
    capture.steps.forEach(s => {
      const name = s.step, pushes = events(s.dataLayer), fired = pushes.map(p => p.event);
      pushes.forEach(p => {
        const ev = p.event;
        if (has(expected, ev)) return;
        const near = names.find(e => e.replace(/_/g, "") === String(ev).toLowerCase().replace(/[^a-z]/g, ""));
        if (near) add("misnamed_event", "high", name, ev, `'${ev}' should be '${near}'`, `The page pushes '${ev}'. GA4 only recognises '${near}', so this step is missing from ecommerce reports.`,
          `Rename the dataLayer event '${ev}' to '${near}' and update the GTM trigger that listens for it.`, { push: p });
        else if (!/^[a-z][a-z0-9_]{0,39}$/.test(ev)) add("event_name_format", "medium", name, ev, `'${ev}' is not a valid GA4 event name`, "GA4 event names are snake_case, start with a letter and have at most 40 characters.", `Rename '${ev}' to snake_case.`, { push: p });
      });
      names.forEach(ev => {
        const spec = expected[ev];
        if (onStep(name, spec.steps) && !fired.includes(ev) && !found.some(f => f.rule === "misnamed_event" && f.step === name && f.title.endsWith(`'${ev}'`)))
          add("missing_event", "high", name, ev, `'${ev}' never ${s.pushed ? "reaches GA4" : "fires"} on the ${name} step`, `The tracking plan expects '${ev}' on the ${name} step, but ${s.pushed ? "no tag sent it" : "the page pushed nothing with that name"}.`,
            `Add a GTM tag (or a dataLayer push in the site code) that sends '${ev}' with ${Object.keys(spec.params).join(", ")}.`, { fired_on_step: fired });
      });
      pushes.forEach(p => {
        const ev = p.event;
        if (!has(expected, ev)) return;
        const spec = expected[ev];
        Object.keys(spec.params).forEach(k => {
          const kind = spec.params[k];
          if (!has(p, k)) add("missing_param", ["currency", "value", "transaction_id"].includes(k) ? "high" : "medium", name, ev, `'${ev}' has no '${k}'`,
            `'${k}' is required for '${ev}'. Without it GA4 drops revenue or cannot build the report.`, `Add '${k}' to the '${ev}' push (data layer variable in GTM).`, { push: p });
          else if (!typeOk(p[k], kind)) add("wrong_type", "medium", name, ev, `'${ev}'.${k} is ${kindOf(p[k])}, should be ${KINDS[kind]}`,
            `'${k}' is sent as ${JSON.stringify(p[k])}. GA4 expects ${KINDS[kind]}${kind === "number" ? "; it can't add up text." : "."}`, `Send '${k}' as ${KINDS[kind]} in the '${ev}' push.`, { push: p });
        });
        (Array.isArray(p.items) ? p.items : []).forEach((item, i) => isObj(item) && Object.keys(plan.items_required).forEach(k => {
          if (!has(item, k)) add("item_incomplete", "medium", name, ev, `item ${i + 1} in '${ev}' has no '${k}'`, `Item '${has(item, "item_name") ? item.item_name : i + 1}' is missing '${k}', so it cannot be joined to product data.`,
            `Fill '${k}' for every item in the '${ev}' items array.`, { item });
        }));
        const ok = new Set([...Object.keys(spec.params), ...plan.allowed_extra_params, "event", "ecommerce", "gtm.uniqueEventId"]);
        Object.keys(p).forEach(k => { if (!plan.pii_param_names.includes(k) && !ok.has(k)) add("unplanned_param", "low", name, ev, `'${ev}' sends unplanned '${k}'`, `'${k}' is not in the tracking plan.`, `Remove '${k}' or add it to the plan.`, { push: p }); });
      });
      names.forEach(ev => {
        const key = expected[ev].once_per, pushed = s.pushed || s.dataLayer;
        if (!key) return;
        const mine = pushed.filter(p => p.event === ev && has(p, key)), sent = s.hits.filter(h => h.en === ev), id = tx => JSON.stringify([ev, tx]), ids = new Set(mine.map(p => id(p[key])));
        mine.forEach(p => { const k = id(p[key]); if (!seenTx.has(k)) seenTx.set(k, []); seenTx.get(k).push(name); });
        if (ids.size === 1 && sent.length > 1) { const k = [...ids][0]; seenHits.set(k, (seenHits.get(k) || []).concat(sent)); }
      });
      const flagged = new Set();
      [...pushes, ...s.hits.map(h => Object.assign({ event: h.en }, h.params || {}))].forEach(p => flatten(p, "", []).forEach(([k, v]) => {
        if (!isPii(k, v, plan) || flagged.has(p.event + "\n" + k)) return;
        flagged.add(p.event + "\n" + k);
        add("pii", "critical", name, p.event, `personal data in '${p.event}'.${k}`, "GA4 terms forbid sending personal data. An email address in an event parameter is stored in GA4 and in any linked BigQuery export.",
          `Remove '${k}' from the '${p.event}' push. If the email is needed, hash it server-side for user-provided data, never in event params.`, { param: k, value: mask(v) });
      }));
      s.hits.forEach(h => {
        if (h.consent !== "granted") add("consent_leak", "critical", name, h.en, `'${h.en}' sent before consent`,
          `A GA4 hit for '${h.en}' left the browser while analytics_storage was '${h.consent}'. Under consent mode v2 this hit should wait or be cookieless.`,
          "Make the GA4 config tag wait for the consent update (consent initialization trigger, 'require additional consent: analytics_storage').", { hit: h });
      });
    });
    seenTx.forEach((steps, k) => {
      const [ev, raw] = JSON.parse(k), tx = text(raw), sent = seenHits.get(k) || [], n = Math.max(steps.length, sent.length);
      if (n < 2) return;
      const ids = [...new Set(sent.map(h => text((h.params || {})[expected[ev].once_per])))].sort(), tags = sent.filter(h => h.tag).map(h => h.tag), evidence = { transaction_id: raw, count: n };
      if (ids.length) evidence.sent_as = ids;
      if (tags.length) evidence.tags = tags;
      add("duplicate_event", "critical", steps[0], ev, `'${ev}' is sent ${n} times for ${tx}`,
        `GA4 receives ${n} hits for the order '${tx}'${ids.length > 1 ? ` under different IDs (${ids.join(", ")}), so it can't tell they are one order. Its revenue is counted ${n} times.` : `. GA4 can drop a web purchase that repeats an ID, but its exports and other tools may count it ${n} times.`}`,
        `Send ${ev} once: ${new Set(tags).size > 1 ? `pause '${tags[tags.length - 1]}' in GTM.` : "remove the second listener, and guard on transaction_id (cookie or sessionStorage)."}`, evidence);
    });
    const order = capture.steps.map(s => s.step);
    found.sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity) || order.indexOf(a.step) - order.indexOf(b.step) || (a.rule < b.rule ? -1 : a.rule > b.rule ? 1 : 0));
    found.forEach((f, i) => { f.id = "F-" + String(i + 1).padStart(2, "0"); f.evidence = redact(f.evidence, plan); ["title", "detail", "fix", "event"].forEach(k => { f[k] = redact(f[k], plan); }); });
    return { findings: found, counts: countOf(found), health: health(countOf(found)) };
  }

  /* ---------------------------------------------------------------- Meta: pixel against server */
  function capi(capture, server) {
    const rows = [], findings = [], used = new Set(), pairs = new Map(), free = f => { const i = server.findIndex((e, j) => !used.has(j) && f(e)); return i < 0 ? undefined : i; };
    /* equal IDs first, so an event without one can't take another's partner */
    capture.steps.forEach(s => (s.pixel || []).forEach(b => { const i = free(e => e.event_name === b.event_name && e.event_id === b.event_id); if (i !== undefined) { used.add(i); pairs.set(b, i); } }));
    capture.steps.forEach(s => (s.pixel || []).forEach(b => {
      const match = pairs.get(b);
      const row = (server_id, status) => rows.push({ event: b.event_name, step: s.step, browser_id: b.event_id, server_id, status });
      if (match !== undefined) return row(server[match].event_id, "deduplicated");
      const other = free(e => e.event_name === b.event_name);
      if (other === undefined) return row(null, "browser only");
      used.add(other);
      const sid = server[other].event_id;
      row(sid, "counted twice");
      findings.push({ rule: "capi_dedup", severity: b.event_name === "Purchase" ? "critical" : "high", step: s.step, event: b.event_name, title: `Meta ${b.event_name} is counted twice (pixel + CAPI)`,
        detail: b.event_id ? `The browser sends eventID '${b.event_id}' and the server sends '${sid}'. They differ, so Meta keeps both.` : `The browser ${b.event_name} has no eventID, so Meta cannot match it to the server event '${sid}'.`,
        fix: b.event_id ? `Generate one ID per ${b.event_name} and send it from both sides (e.g. the server's '${sid}' format).` : `Pass {eventID: '${sid}'} (the same ID the server sends) as the fourth argument to fbq('track', '${b.event_name}').`,
        evidence: { pixel: { event_name: b.event_name, event_id: b.event_id }, server: server[other] } });
    }));
    server.forEach((e, i) => { if (!used.has(i)) rows.push({ event: e.event_name, step: "-", browser_id: null, server_id: e.event_id, status: "server only" }); });
    return { rows, findings };
  }

  /* ---------------------------------------------------------------- container lint */
  const PII = ["email", "user_email", "phone", "first_name", "last_name", "address"];
  function lint(container, capture, plan) {
    const cv = container.containerVersion, tags = cv.tag || [], triggers = cv.trigger || [], variables = cv.variable || [], out = [];
    const trig = Object.fromEntries(triggers.map(t => [t.triggerId, t])), pushed = [...new Set(capture.steps.flatMap(s => s.dataLayer.map(p => p.event)).filter(Boolean))];
    const add = (rule, severity, title, detail, fix, evidence, explains) => out.push({ rule, severity, title, detail, fix, evidence, explains: explains || [] });
    const active = tags.filter(t => !t.paused), ga4 = active.filter(t => t.type === GA4_EVENT), byEvent = new Map();
    ga4.forEach(t => {
      const on = new Set((t.firingTriggerId || []).filter(i => has(trig, i)).map(i => triggerEvent(trig[i])).filter(x => x !== null)), ev = param(t, "eventName");
      if (!byEvent.has(ev)) byEvent.set(ev, []);
      byEvent.get(ev).push([t, on]);
    });
    byEvent.forEach((ts, ev) => {
      if (ts.length < 2) return;
      const shared = [...ts[0][1]].filter(x => ts.every(y => y[1].has(x))).sort(), n = ts.map(x => x[0].name);
      if (shared.length) add("gtm_duplicate_tag", "critical", `${ts.length} GA4 tags send '${ev}' on the same trigger event`,
        `Tags ${n.map(repr).join(", ")} all fire on the '${shared.join(", ")}' dataLayer event, so GA4 receives '${ev}' ${ts.length} times.`, `Pause or delete ${repr(n[n.length - 1])}; keep one GA4 event tag per event.`, { tags: n }, [`duplicate_event:${ev}`]);
    });
    const plain = s => s.replace(/_/g, "").toLowerCase();
    triggers.forEach(t => {
      const ev = triggerEvent(t), users = active.filter(x => (x.firingTriggerId || []).includes(t.triggerId)).map(x => x.name);
      if (!ev || /^(gtm\.|consent_)/.test(ev) || !users.length || pushed.includes(ev)) return;
      const near = pushed.find(p => plain(p) === plain(ev)), who = users.map(repr).join(", ");
      add("gtm_dead_trigger", "high", `trigger ${repr(t.name)} waits for '${ev}', which the site never pushes`,
        near ? `The site pushes ${repr(near)} instead, so ${who} never fires.` : `No page in the funnel pushes '${ev}', so ${who} never fires.`,
        near ? `Change the site to push '${ev}' (preferred, GA4 name) or the trigger to listen for ${repr(near)}.` : `Push '${ev}' from the site or remove the tag.`,
        { trigger: t.name, listens_for: ev, site_pushes: near === undefined ? null : near }, near ? [`misnamed_event:${near}`] : []);
    });
    Object.keys(plan.events).forEach(ev => {
      if (ev !== "page_view" && !byEvent.has(ev)) add("gtm_missing_tag", "high", `no GA4 event tag for '${ev}'`, `The container has no GA4 event tag that sends '${ev}', so even a correct dataLayer push would not reach GA4.`,
        `Add a GA4 event tag 'GA4 - ${ev}' on a custom-event trigger for '${ev}', with ecommerce data on.`, { planned_event: ev }, [`missing_event:${ev}`]);
    });
    ga4.forEach(t => table(t, "eventSettingsTable").forEach(r => {
      const v = (r.parameterValue || "").replace(/^[{} ]+|[{} ]+$/g, "").toLowerCase();
      if (PII.includes((r.parameter || "").toLowerCase()) || PII.some(p => v.includes(p))) add("gtm_pii_param", "critical", `${repr(t.name)} maps personal data into '${r.parameter}'`,
        `The tag sends '${r.parameter}' = ${r.parameterValue}, which puts customer data into GA4.`, `Delete the '${r.parameter}' row from ${repr(t.name)} and the variable behind it.`,
        { tag: t.name, parameter: r.parameter, value: r.parameterValue }, [`pii:${param(t, "eventName")}`]);
    }));
    active.forEach(t => {
      const google = t.type === GA4_EVENT || t.type === GOOGLE_TAG, status = statusOf(t);
      if (google && status === "NOT_NEEDED") add("gtm_consent_setting", "critical", `${repr(t.name)} doesn't wait for consent`,
        "Its consent setting is 'No additional consent required', which switches off the check Google tags do on their own. It sends a hit on every page load, whatever the visitor chose.",
        `In ${repr(t.name)} > Advanced > Consent settings, require analytics_storage, and fire it on the consent update too.`, { tag: t.name, type: t.type, consentStatus: "NOT_NEEDED" },
        [`consent_leak:${t.type === GOOGLE_TAG ? "page_view" : param(t, "eventName")}`]);
      if (!google && t.type !== CONSENT_DEFAULT && status !== "NEEDED") add("gtm_consent_setting", "high", `${repr(t.name)} has no consent requirement`,
        "Google tags adjust to consent mode on their own; custom HTML tags such as a Meta pixel do not. This one fires on every page whatever the visitor chose.",
        `In ${repr(t.name)} > Advanced > Consent settings, require additional consent for ad_storage.`, { tag: t.name, type: t.type, consentStatus: status === undefined ? null : status });
    });
    const [used, read] = inUse(cv);
    triggers.forEach(t => { if (!used.has(t.triggerId)) add("gtm_unused", "low", `trigger ${repr(t.name)} is not used by any tag`, "Unused triggers make the container harder to reason about.", "Delete it.", { trigger: t.name }); });
    variables.forEach(v => { if (!read.has(v.name)) add("gtm_unused", "low", `variable ${repr(v.name)} is not used by any tag`, "Unused variables make the container harder to reason about.", "Delete it.", { variable: v.name }); });
    out.sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity));
    out.forEach((f, i) => { f.id = "G-" + String(i + 1).padStart(2, "0"); });
    return out;
  }

  /* ---------------------------------------------------------------- preview */
  const keyOf = f => `${f.rule}:${f.step}:${f.event}`;
  function outcome(container, sessions, plan, server, policy, mix, reference) {
    const names = Object.keys(sessions), runs = Object.fromEntries(names.map(k => [k, simulate(container, sessions[k])])), ref = runs[reference || "EEA/accept"] || runs[names[0]];
    const found = audit(received(ref), plan).findings.concat(server ? capi(ref, server).findings : []), leaks = [], losses = [];
    let total = 0, counted = 0;
    names.forEach(k => {
      const j = judge(runs[k], policy[runs[k].region] || "opt-in"), [region, choice] = k.split("/"), share = ((mix[region] || {})[choice]) || 0;
      ["ga4", "meta"].forEach(vendor => { j[vendor].leaks.forEach(x => leaks.push(Object.assign({ visitor: k, vendor }, x))); j[vendor].losses.forEach(x => losses.push(Object.assign({ visitor: k, vendor }, x))); });
      total += share;
      counted += share * runs[k].steps.reduce((a, s) => a + s.hits.filter(h => h.en === "purchase").length, 0);
    });
    return { health: health(countOf(found)), findings: found.map(f => ({ key: keyOf(f), severity: f.severity, title: f.title })), leaks, losses, purchases_per_100: Math.round(1000 * counted / (total || 1)) / 10,
      hits: ref.steps.flatMap(s => s.hits.map(h => [s.step, h.en, h.tag, h.consent])), lint: lint(container, ref, plan).map(f => ({ key: `${f.rule}:${f.title}`, severity: f.severity, title: f.title })) };
  }
  function compare(before, after) {
    const b = new Map(before.findings.map(f => [f.key, f])), a = new Map(after.findings.map(f => [f.key, f])), id = x => [x.visitor, x.vendor, x.step, x.event].join("|"), old = new Set(before.leaks.map(id));
    const introduced = [...a.values()].filter(f => !b.has(f.key)), new_leaks = after.leaks.filter(x => !old.has(id(x)));
    return { fixed: [...b.values()].filter(f => !a.has(f.key)), introduced, open: [...a.values()].filter(f => b.has(f.key)), new_leaks, safe: !new_leaks.length && !introduced.some(f => f.severity === "critical" || f.severity === "high") };
  }
  function preview(current, draft, sessions, plan, server, policy, mix) {
    const before = outcome(current, sessions, plan, server, policy, mix), after = outcome(draft, sessions, plan, server, policy, mix);
    const r = compare(before, after), not_simulated = unsupported(draft), live = unsupported(current), unchecked = not_simulated.filter(x => !live.includes(x));
    /* nothing is safe because it could not be replayed */
    return Object.assign({ before, after }, r, { not_simulated, unchecked, safe: r.safe && !unchecked.length });
  }

  const api = { onStep, createPage, simulate, received, unsupported, apply, diff, judge, allowed, audit, capi, lint, health, countOf, preview, redact, mask, isPii, typeOk, triggerEvent, param, table, defaults, needs, keyOf, BadEdit };
  if (typeof module === "object" && module.exports) module.exports = api; else root.Tally = api;
})(typeof globalThis === "object" ? globalThis : this);
