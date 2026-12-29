// Runs web/engine.js on the cases from stdin and prints what it returns. Used by test_engine.py.
const path = require("path"), T = require(path.join(__dirname, "..", "trackaudit", "web", "engine.js"));
const H = require(path.join(__dirname, "..", "trackaudit", "web", "har.js"));
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const { base, sessions, plan, server, policy, mix } = input;
const run = c => {
  if (c.kind === "audit") return T.audit(c.capture, plan);
  if (c.kind === "capi") return T.capi(c.capture, c.server || server);
  if (c.kind === "har") {
    try { const cap = H.read(c.har, plan); return { cap, rep: H.check(cap, c.plan || plan) }; } catch (e) { if (e instanceof H.NotHar) return { bad: e.message }; throw e; }
  }
  if (c.kind === "learn") return H.learn(c.steps, c.plan || plan);
  if (c.kind === "planDiff") return H.planDiff(c.from, c.to);
  if (c.kind === "open") return { draft: T.apply(c.container, c.edits), lint: T.lint(c.container, sessions[c.shop]["EEA/accept"], plan) };
  if (c.kind === "simulate") return T.simulate(base[c.version], sessions[c.shop][c.visitor]).steps.map(s => ({ hits: s.hits, pixel: s.pixel, blocked: s.blocked, consent: s.consent }));
  if (c.kind === "lint") return T.lint(base[c.version], sessions[c.shop]["EEA/accept"], plan);
  if (c.kind === "diff") return T.diff(base[c.from], base[c.to]);
  try {
    const draft = T.apply(base[c.version], c.edits);
    return { draft, diff: T.diff(base[c.version], draft), preview: T.preview(base[c.version], draft, sessions[c.shop], plan, server, c.policy || policy, mix) };
  } catch (e) { if (e instanceof T.BadEdit) return { bad: e.message }; throw e; }
};
process.stdout.write(JSON.stringify(input.cases.map(run)));
