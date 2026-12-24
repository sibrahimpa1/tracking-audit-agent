/* Tag layer of the synthetic demo shop. The pages only push to the dataLayer and call fbq; what
   leaves the page is decided by the GTM container in gtm.js, run by engine.js. GA4 hits and Meta
   events end up in window.__hits and window.__pixel with the consent state at the moment they were
   sent. Nothing leaves the browser.
   Audit mode takes ?audit=1&choice=accept|analytics|reject|none|gpc&region=EEA|US-CA|US */
(function () {
  var q = new URLSearchParams(location.search), choice = q.get("choice") || "accept", gpc = choice === "gpc";
  var ANSWERS = { accept: { analytics_storage: "granted", ad_storage: "granted" }, analytics: { analytics_storage: "granted", ad_storage: "denied" },
    reject: { analytics_storage: "denied", ad_storage: "denied" } };
  var run = Tally.createPage(window.__container.containerVersion, { region: q.get("region") || "EEA", gpc: gpc, page: location.pathname.split("/").pop(), title: document.title });
  var now = function () { return Math.round(performance.now()); };
  window.dataLayer = [];
  window.__times = [];
  window.__calls = [];
  window.__hits = run.hits;
  window.__pixel = run.pixel;
  window.__choice = choice;
  window.dataLayer.push = function (p) {
    var t = now();
    Array.prototype.push.call(this, p);
    window.__times.push(t);
    run.push(p, t);
    return this.length;
  };
  window.fbq = function (cmd, name, params, opts) {
    if (cmd !== "track") return;
    var c = { event_name: name, event_id: (opts && opts.eventID) || null, params: params || {}, at: window.dataLayer.length, t: now() };
    window.__calls.push(c);
    run.call(c, c.t);
  };
  window.ecommerce = function (name, ecom) { dataLayer.push({ ecommerce: null }); dataLayer.push(Object.assign({ event: name }, ecom)); };
  window.answer = function (c) { if (ANSWERS[c]) dataLayer.push({ event: "consent_update", consent: ANSWERS[c] }); };
  /* after the first page the banner has been answered: the stored choice comes back before GTM loads */
  window.restoreConsent = function () { answer(choice); };
  window.startGtm = function () { dataLayer.push({ event: "gtm.js" }); };
})();
