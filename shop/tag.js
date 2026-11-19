/* Mini tag layer for the synthetic demo shop. It mimics what GTM + GA4 do with consent mode v2:
   pushes go to window.dataLayer, and every GA4 "hit" is recorded in window.__hits together with
   the consent state at the moment it was sent. Nothing leaves the browser. */
window.dataLayer = window.dataLayer || [];
window.__hits = [];
window.__consent = { analytics_storage: "denied", ad_storage: "denied" };
function gtag(cmd, name, params) {
  if (cmd === "consent") { Object.assign(window.__consent, params || {}); window.dataLayer.push({ event: "consent_" + name, consent: Object.assign({}, window.__consent) }); return; }
  if (cmd === "event") {
    window.dataLayer.push(Object.assign({ event: name }, params || {}));
    if (window.__consent.analytics_storage === "granted" || name === "page_view" && window.__sendEarly) {
      window.__hits.push({ en: name, params: params || {}, consent: window.__consent.analytics_storage, page: location.pathname.split("/").pop() });
    }
  }
}
function ecommerce(name, ecom) { window.dataLayer.push({ ecommerce: null }); gtag("event", name, ecom); }

/* Meta pixel mimic: records what fbq would send, with the eventID used for CAPI deduplication. */
window.__pixel = [];
function fbq(cmd, name, params, opts) {
  if (cmd !== "track") return;
  window.__pixel.push({ event_name: name, event_id: (opts && opts.eventID) || null, params: params || {},
    consent: window.__consent.ad_storage, page: location.pathname.split("/").pop() });
}
