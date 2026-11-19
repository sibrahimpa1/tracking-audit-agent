/* Audit mode (?audit=1): run the page's scripted user actions, then write everything the page
   pushed and sent into <pre id="__audit"> so a headless browser can read it with --dump-dom. */
(function () {
  if (!/[?&]audit=1/.test(location.search)) return;
  window.addEventListener("load", function () {
    if (window.auditActions) window.auditActions();
    setTimeout(function () {
      var pre = document.createElement("pre");
      pre.id = "__audit";
      pre.textContent = JSON.stringify({ page: location.pathname.split("/").pop(), dataLayer: window.dataLayer, hits: window.__hits, pixel: window.__pixel || [] });
      document.body.appendChild(pre);
    }, 50);
  });
})();
