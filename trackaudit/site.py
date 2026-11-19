"""Static live demo: a dashboard over the full report. One HTML file, inline CSS/JS/SVG, no CDNs."""
from __future__ import annotations

import json
from pathlib import Path

KEYS = ("findings", "counts", "health", "funnel", "checklist", "plan", "timeline", "gtm", "meta", "compare")


def build(report: dict, out: Path) -> Path:
    data = {k: report.get(k) for k in KEYS}
    data["site"] = report["capture"]["site"]
    html = TEMPLATE.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tracking audit</title>
<style>
:root{--bg:#f3f2ee;--surface:#fcfcfb;--panel:#ffffff;--ink:#0b0b0b;--ink2:#52514e;--muted:#8a877e;--line:#e6e3db;--side:#121216;--side-ink:#d8d6cf;--side-muted:#8d8b85;
--accent:#6250d6;--accent-soft:#efedfc;--s1:#2a78d6;--s2:#eb6834;--crit:#d03b3b;--serious:#ec835a;--warn:#fab219;--good:#0ca30c;--lowc:#9aa3ad;--code:#f4f3ef;--track:#ecebe6}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){--bg:#111110;--surface:#1a1a19;--panel:#1d1d1c;--ink:#f0efec;--ink2:#c3c2b7;--muted:#8f8d84;--line:#2e2d2a;--side:#0b0b0a;
--accent:#9085e9;--accent-soft:#2a2740;--s1:#3987e5;--s2:#d95926;--code:#252523;--track:#2c2b28}}
:root[data-theme="dark"]{--bg:#111110;--surface:#1a1a19;--panel:#1d1d1c;--ink:#f0efec;--ink2:#c3c2b7;--muted:#8f8d84;--line:#2e2d2a;--side:#0b0b0a;--accent:#9085e9;--accent-soft:#2a2740;--s1:#3987e5;--s2:#d95926;--code:#252523;--track:#2c2b28}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.5 -apple-system,"Segoe UI",Inter,Helvetica,Arial,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.app{display:grid;grid-template-columns:236px minmax(0,1fr);min-height:100vh}
aside{background:var(--side);color:var(--side-ink);padding:18px 14px;position:sticky;top:0;height:100vh;overflow:auto}
.logo{display:flex;gap:10px;align-items:center;font-weight:750;font-size:15px;color:#fff;margin:2px 6px 4px}.logo i{width:26px;height:26px;border-radius:8px;background:linear-gradient(135deg,#6250d6,#2a78d6);display:block}
.site{font-size:12px;color:var(--side-muted);margin:0 6px 18px 42px}
.nav a{display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:9px;color:var(--side-ink);font-size:14px;margin-bottom:2px}
.nav a:hover{background:#1f1f25;text-decoration:none}.nav a.on{background:#262433;color:#fff}.nav b{font-weight:600;font-size:11.5px;background:#2b2b33;color:#cfcdf6;border-radius:999px;padding:1px 8px}
.sect{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--side-muted);margin:16px 10px 6px}
.ext a{display:block;font-size:13px;color:var(--side-muted);padding:5px 10px}.ext a:hover{color:#fff}
.demo{margin:18px 6px 0;font-size:11.5px;color:var(--side-muted);border-top:1px solid #26262b;padding-top:12px}
main{padding:22px 30px 60px;max-width:1280px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:18px}
h1{font-size:23px;margin:0 0 4px;letter-spacing:-.02em}h2{font-size:15px;margin:0 0 12px}.lede{color:var(--ink2);margin:0;max-width:760px}
.theme{border:1px solid var(--line);background:var(--panel);color:var(--ink2);border-radius:9px;padding:6px 10px;font:inherit;font-size:13px;cursor:pointer}
.grid{display:grid;gap:14px}.g4{grid-template-columns:repeat(4,1fr)}.g3{grid-template-columns:repeat(3,1fr)}.g2{grid-template-columns:repeat(2,minmax(0,1fr))}.g21{grid-template-columns:minmax(0,2fr) minmax(0,1fr)}.g12{grid-template-columns:minmax(0,1fr) minmax(0,2fr)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:16px 18px}
.kpi .v{font-size:30px;font-weight:750;letter-spacing:-.02em;line-height:1.1}.kpi .l{font-size:12.5px;color:var(--ink2);margin-top:4px}.kpi .d{font-size:12px;color:var(--muted);margin-top:6px}
.sev{display:inline-flex;align-items:center;gap:6px;font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;padding:2px 9px 2px 7px;border-radius:999px;background:var(--code);color:var(--ink)}
.sev i{width:8px;height:8px;border-radius:50%;display:block}
.dot-critical{background:var(--crit)}.dot-high{background:var(--serious)}.dot-medium{background:var(--warn)}.dot-low{background:var(--lowc)}
.src{font-size:11px;font-weight:650;padding:2px 7px;border-radius:6px;background:var(--accent-soft);color:var(--accent);white-space:nowrap}
.row{display:grid;grid-template-columns:54px 112px 78px minmax(0,1fr) 120px;gap:12px;align-items:center;padding:11px 12px;border-top:1px solid var(--line);color:var(--ink)}
.row:first-child{border-top:0}.row:hover{background:var(--surface);text-decoration:none}.row .id{font:600 12.5px ui-monospace,Menlo,monospace;color:var(--muted)}.row .t{font-weight:620}.row .x{font-size:12.5px;color:var(--ink2)}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 12px}.chip{border:1px solid var(--line);background:var(--panel);color:var(--ink2);border-radius:999px;padding:5px 12px;font:inherit;font-size:13px;cursor:pointer}.chip.on{background:var(--ink);color:var(--panel);border-color:var(--ink)}
pre{background:var(--code);border-radius:10px;padding:12px;overflow:auto;font:12.5px/1.5 ui-monospace,Menlo,monospace;margin:0;max-height:440px;white-space:pre-wrap}
.bad{background:rgba(208,59,59,.14);border-radius:4px}.miss{color:var(--crit)}
.fix{border-left:3px solid var(--accent);padding:8px 12px;background:var(--accent-soft);border-radius:0 8px 8px 0}
.rej{color:var(--crit);font-size:13px;margin-top:8px}.note{font-size:12.5px;color:var(--muted)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 10px;border-top:1px solid var(--line);font-size:13.5px;vertical-align:top}th{border-top:0;font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.tag{font:12px ui-monospace,Menlo,monospace;background:var(--code);padding:2px 7px;border-radius:6px;margin:1px 3px 1px 0;display:inline-block}
.st{font-size:12px;font-weight:650;padding:2px 9px;border-radius:999px;white-space:nowrap}.st-ok{background:rgba(12,163,12,.14);color:var(--good)}.st-bad{background:rgba(208,59,59,.14);color:var(--crit)}.st-info{background:var(--code);color:var(--ink2)}
.chk label{display:flex;gap:12px;align-items:flex-start;padding:10px 4px;border-top:1px solid var(--line);cursor:pointer}.chk label:first-child{border-top:0}.chk .done{text-decoration:line-through;color:var(--muted)}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;color:var(--ink2);margin-top:10px}.legend span{display:inline-flex;align-items:center;gap:6px}.legend i{width:10px;height:10px;border-radius:3px;display:block}
.tip{position:fixed;pointer-events:none;background:var(--ink);color:var(--panel);font-size:12.5px;padding:6px 9px;border-radius:8px;max-width:280px;z-index:10;display:none}
svg text{fill:var(--ink2);font-size:12px}svg .lbl{fill:var(--ink);font-weight:600}
.banner{background:var(--accent-soft);color:var(--accent);font-size:12.5px;border-radius:10px;padding:7px 12px;margin-bottom:16px}
.mob{display:none}
@media (max-width:980px){.app{grid-template-columns:1fr}aside{position:static;height:auto}.g4{grid-template-columns:repeat(2,1fr)}.g3,.g2,.g21,.g12{grid-template-columns:1fr}main{padding:16px}.row{grid-template-columns:48px 100px minmax(0,1fr)}.row .hs{display:none}}
</style></head><body>
<div class="app"><aside><div class="logo"><i></i>Tracking audit</div><div class="site" id="sitename"></div><nav class="nav" id="nav"></nav>
<div class="sect">Demo shops</div><div class="ext"><a href="shop/index.html">Shop with the bugs ↗</a><a href="shop-fixed/index.html">Shop after the fixes ↗</a></div>
<div class="demo">Demo on synthetic data: a made-up shop with planted bugs, a synthetic GTM export and CAPI log. Captured by a real headless browser.</div></aside>
<main id="app"></main></div><div class="tip" id="tip"></div>
<script>
const D=/*__DATA__*/null;
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const SEV=["critical","high","medium","low"],SC={critical:"var(--crit)",high:"var(--serious)",medium:"var(--warn)",low:"var(--lowc)"};
const sev=s=>`<span class="sev"><i class="dot-${s}"></i>${s}</span>`;
const srcOf=f=>f.id[0]==="M"?"Meta CAPI":f.id[0]==="G"?"GTM":"Browser";
const ALL=()=>D.findings.concat(D.gtm?D.gtm.findings.map(g=>({...g,step:"container",event:(g.evidence.tag||g.evidence.trigger||g.evidence.variable||"")})):[]);
let FILT={sev:"all",src:"all"};let DONE={};try{DONE=JSON.parse(localStorage.getItem("ta-done")||"{}")}catch(e){}
const tip=document.getElementById("tip");
function hover(el,html){el.addEventListener("mousemove",e=>{tip.innerHTML=html;tip.style.display="block";tip.style.left=Math.min(e.clientX+14,innerWidth-300)+"px";tip.style.top=(e.clientY+14)+"px"});el.addEventListener("mouseleave",()=>tip.style.display="none")}
function bindTips(){document.querySelectorAll("[data-tip]").forEach(el=>hover(el,el.getAttribute("data-tip")))}
function gauge(v,size=150,label="health"){const r=size/2-12,c=2*Math.PI*r,col=v>=80?"var(--good)":v>=50?"var(--warn)":"var(--crit)";
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${label} ${v} of 100"><circle cx="${size/2}" cy="${size/2}" r="${r}" fill="none" stroke="var(--track)" stroke-width="12"/>
  <circle cx="${size/2}" cy="${size/2}" r="${r}" fill="none" stroke="${col}" stroke-width="12" stroke-linecap="round" stroke-dasharray="${c*v/100} ${c}" transform="rotate(-90 ${size/2} ${size/2})"/>
  <text x="50%" y="48%" text-anchor="middle" style="font-size:${size/4}px;font-weight:750;fill:var(--ink)">${v}</text><text x="50%" y="66%" text-anchor="middle" style="font-size:12px">${label}</text></svg>`}
function donut(counts){const tot=SEV.reduce((a,s)=>a+counts[s],0)||1;let a0=-Math.PI/2;const R=62,r=40,cx=80,cy=80;let segs="";
  SEV.forEach(s=>{if(!counts[s])return;const a1=a0+2*Math.PI*counts[s]/tot-0.04;const p=(a,rad)=>[cx+rad*Math.cos(a),cy+rad*Math.sin(a)];const lg=a1-a0>Math.PI?1:0;
    const [x0,y0]=p(a0,R),[x1,y1]=p(a1,R),[x2,y2]=p(a1,r),[x3,y3]=p(a0,r);
    segs+=`<path d="M${x0},${y0} A${R},${R} 0 ${lg} 1 ${x1},${y1} L${x2},${y2} A${r},${r} 0 ${lg} 0 ${x3},${y3} Z" fill="${SC[s]}" data-tip="${s}: ${counts[s]} finding${counts[s]>1?"s":""}"/>`;a0=a1+0.04});
  return `<div style="display:flex;gap:18px;align-items:center"><svg width="160" height="160" viewBox="0 0 160 160" role="img" aria-label="findings by severity">${segs}<text x="80" y="78" text-anchor="middle" style="font-size:26px;font-weight:750;fill:var(--ink)">${tot}</text><text x="80" y="96" text-anchor="middle">findings</text></svg>
  <div>${SEV.map(s=>`<div style="display:flex;gap:10px;align-items:center;margin:6px 0">${sev(s)}<b>${counts[s]}</b></div>`).join("")}</div></div>`}
function funnelChart(){const rows=D.funnel;const W=380,rowH=44,left=78,maxN=Math.max(...rows.map(r=>r.expected.length));const sx=n=>(W-left-40)*n/maxN;
  let g="";rows.forEach((r,i)=>{const ok=r.expected.filter(e=>r.fired.includes(e)&&!D.findings.some(f=>f.step===r.step&&f.event===e)).length,y=i*rowH+10;
    g+=`<text x="0" y="${y+15}" class="lbl">${esc(r.step)}</text><rect x="${left}" y="${y}" width="${sx(r.expected.length)}" height="12" rx="4" fill="var(--s1)" opacity=".28" data-tip="${esc(r.step)}: ${r.expected.length} planned events"/>
    <rect x="${left}" y="${y+16}" width="${Math.max(sx(ok),2)}" height="12" rx="4" fill="var(--s1)" data-tip="${esc(r.step)}: ${ok} of ${r.expected.length} sent correctly"/>
    <text x="${left+sx(r.expected.length)+8}" y="${y+26}">${ok}/${r.expected.length}</text>`});
  return `<svg viewBox="0 0 ${W} ${rows.length*rowH+6}" width="100%" role="img" aria-label="planned vs correct events per step">${g}</svg><div class="legend"><span><i style="background:var(--s1);opacity:.28"></i>planned events</span><span><i style="background:var(--s1)"></i>sent correctly</span></div>`}
function nav(){const v=(location.hash.slice(1)||"overview").split("/")[0];const items=[["overview","Overview"],["findings","Findings",ALL().length],["timeline","Event timeline"],["funnel","Funnel"],["gtm","GTM container",D.gtm?D.gtm.findings.length:0],["meta","Meta pixel + CAPI",D.meta?D.meta.findings.length:0],["compare","Before / after"],["checklist","Fix checklist",D.checklist.length],["plan","Tracking plan"]];
  document.getElementById("nav").innerHTML=items.map(([k,l,n])=>`<a href="#${k}" class="${(v===k||(v==="finding"&&k==="findings"))?"on":""}">${l}${n?`<b>${n}</b>`:""}</a>`).join("")}
function head(t,l){return `<div class="top"><div><h1>${t}</h1><p class="lede">${l}</p></div><button class="theme" onclick="flip()">◐ Theme</button></div>`}
function overview(){const c=D.counts,cmp=D.compare,leaks=D.timeline.reduce((a,s)=>a+s.events.filter(e=>e.kind==="hit_denied").length,0);
  const dup=(D.meta?D.meta.findings.length:0)+D.findings.filter(f=>f.rule==="duplicate_event").length,roots=D.findings.filter(f=>(f.root_causes||[]).length).length;
  const top=D.findings.filter(f=>f.severity==="critical").map(f=>`<a class="row" href="#finding/${f.id}"><span class="id">${f.id}</span>${sev(f.severity)}<span class="src">${srcOf(f)}</span><span class="t">${esc(f.title)}</span><span class="x hs">${esc(f.step)}</span></a>`).join("");
  return head(`${esc(D.site)}`,"A headless browser walked the funnel and captured every dataLayer push, GA4 hit and Meta pixel event with the consent state at send time. Code checked them against the tracking plan, the GTM container export and the CAPI server log.")+
  `<div class="grid g4" style="margin-bottom:14px"><div class="card kpi"><div class="v">${ALL().length}</div><div class="l">findings across browser, GTM and Meta</div></div>
  <div class="card kpi"><div class="v" style="color:var(--crit)">${dup}</div><div class="l">conversions counted twice</div><div class="d">GA4 purchase + Meta pixel/CAPI</div></div>
  <div class="card kpi"><div class="v" style="color:var(--crit)">${leaks}</div><div class="l">hits sent without consent</div></div>
  <div class="card kpi"><div class="v">${roots}</div><div class="l">browser findings traced to a GTM root cause</div></div></div>
  <div class="grid g3" style="margin-bottom:14px"><div class="card" style="display:flex;flex-direction:column;align-items:center;justify-content:center">${gauge(D.health)}<div class="note">tracking health, before fixes</div></div>
  <div class="card"><h2>Browser + Meta findings by severity</h2>${donut(c)}</div>
  <div class="card"><h2>After the fixes</h2>${cmp?`<div style="display:flex;gap:16px;align-items:center">${gauge(cmp.health_before,110,"before")}<span style="font-size:20px;color:var(--muted)">→</span>${gauge(cmp.health_after,110,"after")}</div>
  <p class="note">${cmp.fixed.length} fixed · ${cmp.open.length} still open · ${cmp.new.length} new. <a href="#compare">Details</a></p>`:""}</div></div>
  <div class="grid g12"><div class="card"><h2>Funnel: planned vs sent correctly</h2>${funnelChart()}</div><div class="card"><h2>Critical: fix first</h2>${top}</div></div>`}
function findings(){const list=ALL().filter(f=>(FILT.sev==="all"||f.severity===FILT.sev)&&(FILT.src==="all"||srcOf(f)===FILT.src));
  const chip=(k,v,l)=>`<button class="chip ${FILT[k]===v?"on":""}" onclick="FILT.${k}='${v}';render()">${l}</button>`;
  return head("Findings","Every finding comes from a rule in code with the evidence that triggered it. Browser findings link to their root cause in the GTM container where one exists.")+
  `<div class="filters">${chip("sev","all","All severities")}${SEV.map(s=>chip("sev",s,s[0].toUpperCase()+s.slice(1))).join("")}<span style="width:12px"></span>${chip("src","all","All sources")}${["Browser","GTM","Meta CAPI"].map(s=>chip("src",s,s)).join("")}</div>
  <div class="card" style="padding:4px 6px">${list.map(f=>`<a class="row" href="#finding/${f.id}"><span class="id">${f.id}</span>${sev(f.severity)}<span class="src">${srcOf(f)}</span><span><span class="t">${esc(f.title)}</span><div class="x">${esc((f.explanation||f.detail).split(". ")[0])}.</div></span><span class="x hs">${esc(f.step)}${(f.root_causes||[]).length?` · cause ${f.root_causes.join(", ")}`:""}</span></a>`).join("")||'<p class="note" style="padding:12px">Nothing matches.</p>'}</div>`}
function diff(exp,act){const lines=[];const ek=new Set(Object.keys(exp)),ak=new Set(Object.keys(act||{}));
  [...new Set([...ek,...ak])].forEach(k=>{const a=act?act[k]:undefined,e=exp[k];let cls="";if(e!==undefined&&a===undefined)cls="miss";else if(e===undefined&&k!=="event")cls="bad";
    else if(typeof e==="string"&&e.startsWith("<")){const t=e.slice(1,-1);if((t==="number"&&typeof a!=="number")||(t==="currency"&&!/^[A-Z]{3}$/.test(a))||(t==="string"&&typeof a!=="string"))cls="bad"}
    lines.push([k,typeof e==="string"&&e.startsWith("<")?e:JSON.stringify(e),a===undefined?"— missing":JSON.stringify(a),cls])});
  return `<table><thead><tr><th>Key</th><th>Plan expects</th><th>Page sent</th></tr></thead><tbody>${lines.map(([k,e,a,c])=>`<tr><td><code>${esc(k)}</code></td><td class="note">${esc(e===undefined?"(not in plan)":e)}</td><td class="${c}"><span class="${c==="bad"?"bad":""}">${esc(a.length>90?a.slice(0,90)+"…":a)}</span></td></tr>`).join("")}</tbody></table>`}
function finding(id){const all=ALL(),f=all.find(x=>x.id===id);if(!f)return head("Not found","");const i=all.indexOf(f);
  const roots=(f.root_causes||[]).map(r=>{const g=D.gtm.findings.find(x=>x.id===r);return `<a class="row" style="grid-template-columns:48px 100px minmax(0,1fr)" href="#finding/${r}"><span class="id">${r}</span>${sev(g.severity)}<span class="t">${esc(g.title)}</span></a>`}).join("");
  const explains=(f.explains||[]).map(k=>D.findings.find(x=>`${x.rule}:${x.event}`===k)).filter(Boolean).map(x=>`<a href="#finding/${x.id}">${x.id}</a> ${esc(x.title)}`).join("<br>");
  return `<p class="note"><a href="#findings">← Findings</a>${i>0?` · <a href="#finding/${all[i-1].id}">${all[i-1].id}</a>`:""}${i<all.length-1?` · <a href="#finding/${all[i+1].id}">${all[i+1].id} →</a>`:""}</p>`+
  head(`${esc(f.id)} · ${esc(f.title)}`,`${sev(f.severity)} <span class="src">${srcOf(f)}</span> &nbsp;step <b>${esc(f.step)}</b> · rule <code>${esc(f.rule)}</code>`)+
  `<div class="grid g2"><div><div class="card" style="margin-bottom:14px"><h2>In plain words</h2><p style="margin:0">${esc(f.explanation||f.detail)}</p>${f.explanation_source?`<div class="note" style="margin-top:8px">Source: ${esc(f.explanation_source)}</div>`:""}
  ${(f.explanation_problems||[]).length?`<div class="rej">The model's text was rejected: ${f.explanation_problems.map(esc).join("; ")}. The rule's wording is shown instead.</div>`:""}</div>
  <div class="card" style="margin-bottom:14px"><h2>Fix</h2><div class="fix">${esc(f.fix)}</div></div>
  ${roots?`<div class="card" style="padding:12px 8px"><h2 style="margin-left:8px">Root cause in the GTM container</h2>${roots}</div>`:""}${explains?`<div class="card"><h2>Explains in the browser</h2><p style="margin:0">${explains}</p></div>`:""}</div>
  <div><div class="card"><h2>${f.expected?"Plan vs what the page sent":"Evidence"}</h2>${f.expected?diff(f.expected,f.evidence.push):`<pre>${esc(JSON.stringify(f.evidence,null,2))}</pre>`}</div></div></div>`}
function timeline(){const K={push:["var(--s1)","dataLayer push"],consent:["var(--muted)","consent update"],hit:["var(--good)","GA4 hit, consent granted"],hit_denied:["var(--crit)","GA4 hit sent without consent"],pixel:["var(--s2)","Meta pixel event"]};
  const lanes=["push","hit","pixel"];const W=900,left=96,step=118;let g="";let y=8;
  D.timeline.forEach(s=>{g+=`<text x="0" y="${y+30}" class="lbl">${esc(s.step)}</text>`;lanes.forEach((ln,li)=>{const evs=s.events.filter(e=>ln==="push"?(e.kind==="push"||e.kind==="consent"):ln==="hit"?e.kind.startsWith("hit"):e.kind==="pixel");const ly=y+li*22+10;
      g+=`<line x1="${left}" y1="${ly}" x2="${W-10}" y2="${ly}" stroke="var(--line)"/>`;
      evs.forEach((e,j)=>{const x=left+12+j*step;const [col,lab]=K[e.kind];const f=D.findings.find(f=>f.step===s.step&&f.event===e.name&&(e.kind==="hit_denied"?f.rule==="consent_leak":e.kind==="pixel"?f.rule==="capi_dedup":e.kind==="push"?!["consent_leak","capi_dedup"].includes(f.rule):false));
        g+=`<g data-tip="${esc(lab)}: <b>${esc(e.name)}</b>${e.id?` · eventID ${esc(e.id)}`:e.kind==="pixel"?" · no eventID":""}${f?` · ${f.id}`:""}"><circle cx="${x}" cy="${ly}" r="${f?7:5.5}" fill="${col}" stroke="var(--panel)" stroke-width="2"/>${f?`<circle cx="${x}" cy="${ly}" r="10" fill="none" stroke="var(--crit)" stroke-width="1.5"/>`:""}<text x="${x+12}" y="${ly+4}" style="font-size:11px">${esc(e.name.length>14?e.name.slice(0,13)+"…":e.name)}</text></g>`})});y+=76});
  return head("Event timeline","Everything each step did, in order: dataLayer pushes, GA4 hits with their consent state, and Meta pixel events. A ring marks an event with a finding. Hover any dot.")+
  `<div class="card"><svg viewBox="0 0 ${W} ${y}" width="100%" role="img" aria-label="event timeline per funnel step">${g}</svg>
  <div class="legend">${Object.values(K).map(([c,l])=>`<span><i style="background:${c};border-radius:50%"></i>${l}</span>`).join("")}<span><i style="border:1.5px solid var(--crit);background:none;border-radius:50%"></i>has a finding</span></div>
  <p class="note">Three lanes per step, top to bottom: dataLayer pushes, GA4 hits, Meta pixel events.</p></div>`}
function funnel(){const rows=D.funnel.map(s=>{const exp=s.expected.map(e=>`<span class="tag" style="${s.fired.includes(e)?"":"text-decoration:line-through;color:var(--crit)"}">${esc(e)}</span>`).join("");
  const extra=s.fired.filter(e=>!s.expected.includes(e)).map(e=>`<span class="tag" style="color:var(--serious)">${esc(e)}</span>`).join("");
  return `<tr><td><b>${esc(s.step)}</b><div class="note">${esc(s.page)}</div></td><td>${exp}</td><td>${extra||"–"}</td><td>${s.hits.map(h=>`<span class="tag" style="${h.consent==="granted"?"":"background:var(--crit);color:#fff"}">${esc(h.en)}${h.consent==="granted"?"":" · no consent"}</span>`).join("")||"–"}</td><td>${s.problems.map(p=>`<a href="#finding/${p}">${p}</a>`).join(", ")||"✓"}</td></tr>`}).join("");
  return head("Funnel coverage","Planned events per step, what actually fired, and which GA4 hits left the browser. Struck-through events never fired; orange ones are not in the plan.")+
  `<div class="card" style="margin-bottom:14px">${funnelChart()}</div><div class="card"><table><thead><tr><th>Step</th><th>Planned</th><th>Unplanned</th><th>GA4 hits</th><th>Findings</th></tr></thead><tbody>${rows}</tbody></table></div>`}
function gtm(){if(!D.gtm)return head("GTM container","No container export loaded.");const g=D.gtm,sm=g.summary;const flagged=new Set(g.findings.map(f=>f.evidence.tag).filter(Boolean));
  return head("GTM container",`${esc(sm.container)}: the container export checked against the tracking plan and the browser capture. Findings here are often the root cause of what the browser showed.`)+
  `<div class="grid g4" style="margin-bottom:14px"><div class="card kpi"><div class="v">${sm.tags}</div><div class="l">tags</div></div><div class="card kpi"><div class="v">${sm.ga4_event_tags}</div><div class="l">GA4 event tags</div></div><div class="card kpi"><div class="v">${sm.triggers}</div><div class="l">triggers</div></div><div class="card kpi"><div class="v">${g.findings.length}</div><div class="l">container findings</div></div></div>
  <div class="grid g2"><div class="card" style="padding:4px 6px">${g.findings.map(f=>`<a class="row" style="grid-template-columns:52px 104px minmax(0,1fr)" href="#finding/${f.id}"><span class="id">${f.id}</span>${sev(f.severity)}<span class="t">${esc(f.title)}</span></a>`).join("")}</div>
  <div class="card"><h2>Tags</h2><table><thead><tr><th>Tag</th><th>Fires on</th><th>Consent</th></tr></thead><tbody>${g.tags.map(t=>`<tr><td>${flagged.has(t.name)?'<span style="color:var(--crit)">● </span>':""}${esc(t.name)}<div class="note">${esc(t.type)}${t.event?` · ${esc(t.event)}`:""}</div></td><td class="note">${t.triggers.map(esc).join(", ")}</td><td class="note">${esc(t.consent)}</td></tr>`).join("")}</tbody></table></div></div>`}
function meta(){if(!D.meta)return head("Meta pixel + CAPI","No CAPI log loaded.");const m=D.meta;const st=s=>s==="deduplicated"?"st-ok":s==="counted twice"?"st-bad":"st-info";
  return head("Meta pixel + Conversions API","Meta counts a browser event and a server event once only when both carry the same event name and event_id. Each pixel event captured in the browser is paired with the server log.")+
  `<div class="grid g21"><div class="card"><table><thead><tr><th>Event</th><th>Step</th><th>Pixel eventID</th><th>Server event_id</th><th>Meta counts it</th></tr></thead><tbody>${m.rows.map(r=>`<tr><td><b>${esc(r.event)}</b></td><td>${esc(r.step)}</td><td><code>${esc(r.browser_id||"— none")}</code></td><td><code>${esc(r.server_id||"—")}</code></td><td><span class="st ${st(r.status)}">${esc(r.status)}</span></td></tr>`).join("")}</tbody></table></div>
  <div class="card" style="padding:4px 6px">${m.findings.map(f=>`<a class="row" style="grid-template-columns:52px 104px minmax(0,1fr)" href="#finding/${f.id}"><span class="id">${f.id}</span>${sev(f.severity)}<span class="t">${esc(f.title)}</span></a>`).join("")}</div></div>`}
function compare(){const c=D.compare;if(!c)return head("Before / after","No second capture loaded.");const by=l=>SEV.map(s=>l.filter(f=>f.severity===s).length);
  const before=SEV.map((s,i)=>by(c.fixed)[i]+by(c.open)[i]),after=SEV.map((s,i)=>by(c.open)[i]+by(c.new)[i]);const max=Math.max(...before,...after,1);const W=520,bw=34;let g="";
  SEV.forEach((s,i)=>{const x=40+i*120,h1=150*before[i]/max,h2=150*after[i]/max;g+=`<rect x="${x}" y="${170-h1}" width="${bw}" height="${h1}" rx="4" fill="var(--s1)" data-tip="${s}: ${before[i]} before"/><rect x="${x+bw+2}" y="${170-h2}" width="${bw}" height="${h2}" rx="4" fill="var(--s2)" data-tip="${s}: ${after[i]} after"/><text x="${x+bw}" y="190" text-anchor="middle">${s}</text>`});
  const li=(l,t,link=true)=>`<div class="card" style="padding:4px 6px"><h2 style="margin:10px 8px">${t} (${l.length})</h2>${l.map(f=>`<a class="row" style="grid-template-columns:52px 104px minmax(0,1fr)" ${link?`href="#finding/${f.id}"`:""}><span class="id">${f.id}</span>${sev(f.severity)}<span class="t">${esc(f.title)}</span></a>`).join("")||'<p class="note" style="margin:8px">None.</p>'}</div>`;
  return head("Before / after","The same funnel captured again after a developer worked through the fix list (the fixed shop). Findings are matched on rule, step and event.")+
  `<div class="grid g3" style="margin-bottom:14px"><div class="card" style="display:flex;gap:14px;align-items:center;justify-content:center">${gauge(c.health_before,120,"before")}${gauge(c.health_after,120,"after")}</div>
  <div class="card" style="grid-column:span 2"><h2>Findings by severity</h2><svg viewBox="0 0 ${W} 200" width="100%" role="img" aria-label="findings before and after">${g}</svg><div class="legend"><span><i style="background:var(--s1)"></i>before</span><span><i style="background:var(--s2)"></i>after</span></div></div></div>
  <div class="grid g3">${li(c.fixed,"Fixed")}${li(c.open,"Still open")}${li(c.new,"New",false)}</div>`}
function checklist(){const n=D.checklist.filter(c=>DONE[c.id]).length;const groups={};D.checklist.forEach(c=>(groups[c.area]=groups[c.area]||[]).push(c));
  return head("Fix checklist",`One task per finding, grouped by where the change happens. Ticks stay in your browser. ${n} of ${D.checklist.length} done.`)+
  `<div class="grid g2">${Object.entries(groups).map(([a,l])=>`<div class="card chk"><h2>${esc(a)}</h2>${l.map(c=>`<label><input type="checkbox" ${DONE[c.id]?"checked":""} onchange="tick('${c.id}',this.checked)"><span><span class="id note">${c.id}</span> ${sev(c.severity)}<div class="${DONE[c.id]?"done":""}">${esc(c.task)}</div></span></label>`).join("")}</div>`).join("")}</div>`}
function tick(id,v){DONE[id]=v;try{localStorage.setItem("ta-done",JSON.stringify(DONE))}catch(e){}render()}
function plan(){return head("Tracking plan","GA4 recommended ecommerce events. The audit is only as good as this file; a client's own plan replaces it without code changes.")+
  `<div class="card"><table><thead><tr><th>Event</th><th>Step</th><th>Required parameters</th></tr></thead><tbody>${Object.entries(D.plan.events).map(([e,s])=>`<tr><td><code>${esc(e)}</code></td><td>${s.steps.map(esc).join(", ")}</td><td>${Object.entries(s.params).map(([k,v])=>`<span class="tag">${esc(k)}: ${esc(v)}</span>`).join("")}${s.once_per?`<span class="tag">once per ${esc(s.once_per)}</span>`:""}</td></tr>`).join("")}</tbody></table>
  <p class="note">Items need ${Object.keys(D.plan.items_required).map(k=>`<code>${k}</code>`).join(", ")}. Never allowed as parameters: ${D.plan.pii_param_names.map(k=>`<code>${k}</code>`).join(", ")}.</p></div>`}
function flip(){const r=document.documentElement,dark=r.dataset.theme?r.dataset.theme==="dark":matchMedia("(prefers-color-scheme: dark)").matches;r.dataset.theme=dark?"light":"dark";try{localStorage.setItem("ta-theme",r.dataset.theme)}catch(e){}}
try{const t=localStorage.getItem("ta-theme");if(t)document.documentElement.dataset.theme=t}catch(e){}
function render(){const h=decodeURIComponent(location.hash.slice(1))||"overview";const [v,arg]=h.split("/");
  const views={overview,findings,timeline,funnel,gtm,meta,compare,checklist,plan,finding:()=>finding(arg)};
  document.getElementById("app").innerHTML=`<div class="banner">Demo on synthetic data: a made-up shop with planted bugs, a synthetic GTM export and a synthetic CAPI log.</div>`+(views[v]||overview)();
  document.getElementById("sitename").textContent=D.site;nav();bindTips();tip.style.display="none";window.scrollTo(0,0)}
window.addEventListener("hashchange",render);render();
</script></body></html>
"""
