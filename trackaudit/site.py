"""Static live demo of the audit report: one HTML file, inline CSS and JS, no CDNs."""
from __future__ import annotations

import json
from pathlib import Path


def build(report: dict, out: Path) -> Path:
    data = {k: report[k] for k in ("findings", "counts", "health", "funnel", "checklist", "plan")}
    data["site"] = report["capture"]["site"]
    html = TEMPLATE.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tracking audit: demo</title>
<style>
:root{--bg:#f5f4f0;--panel:#fff;--ink:#17181c;--muted:#67645b;--line:#e4e1d8;--accent:#7c3aed;--accent-soft:#f1eafe;
--crit:#b91c1c;--crit-soft:#fdeaea;--high:#c2410c;--high-soft:#fff0e5;--med:#a16207;--med-soft:#fdf4dc;--low:#475569;--low-soft:#eef2f6;--ok:#15803d;--ok-soft:#e7f5ec;--code:#f2f1ec}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.banner{background:#17181c;color:#f5f4f0;font-size:13px;text-align:center;padding:7px 12px}
header{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;padding:16px 28px;background:var(--panel);border-bottom:1px solid var(--line)}
.brand{font-weight:800;font-size:18px}.brand small{display:block;font-weight:500;font-size:13px;color:var(--muted)}
nav a{display:inline-block;padding:7px 12px;border-radius:9px;color:var(--ink);font-weight:600;font-size:14px}nav a.on{background:var(--accent-soft);color:var(--accent)}
main{max-width:1180px;margin:0 auto;padding:24px 28px 60px}
h1{font-size:25px;margin:0 0 6px;letter-spacing:-.02em}h2{font-size:17px;margin:24px 0 10px}.lede{color:var(--muted);max-width:820px;margin:0 0 16px}
.top{display:grid;grid-template-columns:220px repeat(4,1fr);gap:12px;margin:16px 0 22px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 16px}.kpi b{display:block;font-size:26px}.kpi span{font-size:13px;color:var(--muted)}
.gauge b{font-size:40px;color:var(--crit)}
.pill{display:inline-block;font-size:12px;font-weight:700;padding:2px 9px;border-radius:999px;white-space:nowrap;text-transform:uppercase;letter-spacing:.03em}
.critical{background:var(--crit-soft);color:var(--crit)}.high{background:var(--high-soft);color:var(--high)}.medium{background:var(--med-soft);color:var(--med)}.low{background:var(--low-soft);color:var(--low)}
.f{display:grid;grid-template-columns:62px 92px 90px minmax(0,1fr);gap:12px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-bottom:8px;color:var(--ink)}
.f:hover{border-color:var(--accent);text-decoration:none}.f .id{font:600 13px ui-monospace,Menlo,monospace;color:var(--muted)}.f .t{font-weight:650}.f .s{font-size:13px;color:var(--muted)}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px;align-items:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:16px}.panel h3{margin:0 0 10px;font-size:15px}
pre{background:var(--code);border-radius:10px;padding:12px;overflow:auto;font:12.5px/1.45 ui-monospace,Menlo,monospace;margin:0;max-height:420px}
.src{font-size:12.5px;color:var(--muted);margin-top:8px}.rej{font-size:13px;color:var(--crit);margin-top:6px}
.fix{border-left:3px solid var(--accent);padding:6px 12px;background:var(--accent-soft);border-radius:0 8px 8px 0}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{text-align:left;padding:10px 12px;border-top:1px solid var(--line);font-size:14px;vertical-align:top}th{background:#faf9f6;border-top:0;font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.ev{display:inline-block;font:12.5px ui-monospace,Menlo,monospace;padding:2px 7px;border-radius:6px;margin:2px 3px 2px 0}
.ev.ok{background:var(--ok-soft);color:var(--ok)}.ev.miss{background:var(--crit-soft);color:var(--crit);text-decoration:line-through}.ev.extra{background:var(--high-soft);color:var(--high)}.ev.leak{background:var(--crit);color:#fff}
.chk label{display:flex;gap:10px;align-items:flex-start;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:11px 14px;margin-bottom:8px;cursor:pointer}
.chk input{margin-top:4px}.chk .area{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}.chk .done{text-decoration:line-through;color:var(--muted)}
code{font:13px ui-monospace,Menlo,monospace;background:var(--code);padding:1px 5px;border-radius:5px}
.flow{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0 4px}.flow span{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:7px 11px;font-size:13.5px}.flow i{font-style:normal;color:var(--muted);align-self:center}
@media (max-width:900px){.top{grid-template-columns:repeat(2,1fr)}.grid{grid-template-columns:1fr}.f{grid-template-columns:52px 80px minmax(0,1fr)}.f .stp{display:none}main{padding:18px 16px 40px}header{padding:12px 16px}}
</style></head><body>
<div class="banner">Demo on synthetic data: a made-up shop with eight deliberate tracking bugs, captured by a real headless browser</div>
<header><div class="brand">Tracking audit agent<small>GA4 and GTM: broken, missing and duplicate events, PII and consent leaks</small></div>
<nav id="nav"><a href="#report">Report</a><a href="#funnel">Funnel</a><a href="#checklist">GTM checklist</a><a href="#plan">Tracking plan</a><a href="shop/index.html">Demo shop ↗</a></nav></header>
<main id="app"></main>
<script>
const D=/*__DATA__*/null;
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const sev=s=>`<span class="pill ${s}">${s}</span>`;
let DONE={};try{DONE=JSON.parse(localStorage.getItem("ta-done")||"{}")}catch(e){}
function report(){
  const c=D.counts;
  const list=D.findings.map(f=>`<a class="f" href="#finding/${f.id}"><span class="id">${f.id}</span>${sev(f.severity)}<span class="s stp">${esc(f.step)}</span><span><span class="t">${esc(f.title)}</span><div class="s">${esc(f.explanation.split(". ")[0])}.</div></span></a>`).join("");
  return `<h1>${esc(D.site)}: tracking audit</h1><p class="lede">A headless browser walked the shop from the home page to the thank-you page, accepted the cookie banner, added to cart and checked out. It captured every dataLayer push and GA4 hit, and code checked them against the tracking plan. Findings are ranked by what they cost you.</p>
  <div class="flow"><span>Walk the funnel in Chrome</span><i>→</i><span>Capture pushes, hits, consent state</span><i>→</i><span>Rules in code vs the tracking plan</span><i>→</i><span>Model explains, code checks the text</span><i>→</i><span>Ranked fixes + GTM checklist</span></div>
  <div class="top"><div class="kpi gauge"><b>${D.health}</b><span>tracking health out of 100</span></div><div class="kpi"><b style="color:var(--crit)">${c.critical}</b><span>critical: consent, PII, double revenue</span></div>
  <div class="kpi"><b style="color:var(--high)">${c.high}</b><span>high: missing or misnamed events</span></div><div class="kpi"><b style="color:var(--med)">${c.medium}</b><span>medium: wrong types, incomplete items</span></div><div class="kpi"><b>${D.funnel.length}</b><span>funnel steps walked</span></div></div>
  ${list}`}
function finding(id){
  const f=D.findings.find(x=>x.id===id);if(!f)return "<p>Unknown finding.</p>";const i=D.findings.indexOf(f);
  const nav=`<p><a href="#report">← All findings</a>${i>0?` · <a href="#finding/${D.findings[i-1].id}">← ${D.findings[i-1].id}</a>`:""}${i<D.findings.length-1?` · <a href="#finding/${D.findings[i+1].id}">${D.findings[i+1].id} →</a>`:""}</p>`;
  return `${nav}<h1>${esc(f.id)} · ${esc(f.title)}</h1><p class="lede">${sev(f.severity)} &nbsp;Step: <b>${esc(f.step)}</b> · Event: <code>${esc(f.event)}</code> · Rule: <code>${esc(f.rule)}</code></p>
  <div class="grid"><div><div class="panel"><h3>In plain words</h3><p>${esc(f.explanation)}</p><div class="src">Source: ${esc(f.explanation_source)}</div>
  ${f.explanation_problems.length?`<div class="rej">The model's text was rejected: ${f.explanation_problems.map(esc).join("; ")}. The rule's own wording is shown instead.</div>`:""}</div>
  <div class="panel"><h3>Fix</h3><div class="fix">${esc(f.fix)}</div></div><div class="panel"><h3>Why it matters</h3><p>${esc(f.detail)}</p></div></div>
  <div><div class="panel"><h3>Evidence captured in the browser</h3><pre>${esc(JSON.stringify(f.evidence,null,2))}</pre></div></div></div>`}
function funnel(){
  const rows=D.funnel.map(s=>{const exp=s.expected.map(e=>`<span class="ev ${s.fired.includes(e)?"ok":"miss"}">${esc(e)}</span>`).join("");
    const extra=s.fired.filter(e=>!s.expected.includes(e)).map(e=>`<span class="ev extra">${esc(e)}</span>`).join("");
    return `<tr><td><b>${esc(s.step)}</b><div class="src">${esc(s.page)}</div></td><td>${exp}</td><td>${extra||"-"}</td><td>${s.hits.map(h=>h.consent==="granted"?`<span class="ev ok">${esc(h.en)}</span>`:`<span class="ev leak" title="sent while analytics_storage was ${esc(h.consent)}">${esc(h.en)} · no consent</span>`).join("")||"-"}</td><td>${s.problems.map(p=>`<a href="#finding/${p}">${p}</a>`).join(", ")||"✓"}</td></tr>`}).join("");
  return `<h1>Funnel coverage</h1><p class="lede">What each step should send according to the plan, what it actually pushed, and which GA4 hits left the browser. Struck-through events never fired; orange ones fired but are not in the plan.</p>
  <table><thead><tr><th>Step</th><th>Planned events</th><th>Unplanned</th><th>GA4 hits sent</th><th>Findings</th></tr></thead><tbody>${rows}</tbody></table>`}
function checklist(){
  const items=D.checklist.map(c=>`<label><input type="checkbox" ${DONE[c.id]?"checked":""} onchange="tick('${c.id}',this.checked)"><span><span class="area">${esc(c.area)} · ${c.id}</span> ${sev(c.severity)}<div class="${DONE[c.id]?"done":""}">${esc(c.task)}</div></span></label>`).join("");
  const n=D.checklist.filter(c=>DONE[c.id]).length;
  return `<h1>GTM change checklist</h1><p class="lede">One task per finding, in priority order, grouped by where the change happens. Ticks stay in your browser. ${n} of ${D.checklist.length} done.</p><div class="chk">${items}</div>`}
function tick(id,v){DONE[id]=v;try{localStorage.setItem("ta-done",JSON.stringify(DONE))}catch(e){}render()}
function plan(){
  const rows=Object.entries(D.plan.events).map(([e,s])=>`<tr><td><code>${esc(e)}</code></td><td>${s.steps.map(esc).join(", ")}</td><td>${Object.entries(s.params).map(([k,v])=>`<code>${esc(k)}</code> ${esc(v)}`).join(" · ")}${s.once_per?` · once per <code>${esc(s.once_per)}</code>`:""}</td></tr>`).join("");
  return `<h1>Tracking plan</h1><p class="lede">The audit is only as good as the plan it checks against. This one follows GA4's recommended ecommerce events. Items must carry ${Object.keys(D.plan.items_required).map(k=>`<code>${k}</code>`).join(", ")}; these parameter names are never allowed: ${D.plan.pii_param_names.map(k=>`<code>${k}</code>`).join(", ")}.</p>
  <table><thead><tr><th>Event</th><th>Step</th><th>Required parameters</th></tr></thead><tbody>${rows}</tbody></table>`}
function render(){const h=decodeURIComponent(location.hash.slice(1))||"report";const [v,arg]=h.split("/");
  const views={report,funnel,checklist,plan,finding:()=>finding(arg)};document.getElementById("app").innerHTML=(views[v]||report)();
  document.querySelectorAll("#nav a").forEach(a=>a.classList.toggle("on",a.getAttribute("href")==="#"+(v==="finding"?"report":v)));window.scrollTo(0,0)}
window.addEventListener("hashchange",render);render();
</script></body></html>
"""
