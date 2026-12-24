/* Audit mode (?audit=1): run the page's scripted user actions one after the other, then write
   everything the page pushed and sent into <pre id="__audit"> so a headless browser can read it. */
(function () {
  if (!/[?&]audit=1/.test(location.search)) return;
  window.addEventListener("load", function () {
    var actions = window.auditActions || [], i = 0;
    (function next() {
      if (i < actions.length) return setTimeout(function () { actions[i++](); next(); }, 350);
      setTimeout(function () {
        var pre = document.createElement("pre");
        pre.id = "__audit";
        pre.textContent = JSON.stringify({ title: document.title, dataLayer: Array.from(window.dataLayer), times: window.__times, calls: window.__calls,
          hits: window.__hits, pixel: window.__pixel, end: Math.round(performance.now()) });
        document.body.appendChild(pre);
      }, 120);
    })();
  });
})();
