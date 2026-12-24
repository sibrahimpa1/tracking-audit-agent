# Tally: GA4, GTM and Meta CAPI tracking audit and monitoring, before broken events cost you data

This agent walks a shop's funnel in a real browser, from the home page through the cookie
banner, add to cart, checkout and the thank-you page. On every step it captures each
`dataLayer` push, each GA4 hit and each Meta pixel event, together with the consent state at
the moment each one was sent. Code checks all of it in four ways:

1. **Browser.** Pushes and hits are checked against the tracking plan. This catches misnamed
   and missing events, missing or wrongly typed parameters, incomplete items, a purchase
   counted twice, personal data in events, and hits sent before consent.
2. **GTM container.** The container export is checked against the capture. This finds the
   root cause of most browser findings: duplicate GA4 tags, triggers waiting for events the
   site never pushes, event tags that don't exist, personal data mapped into parameters,
   custom HTML tags with no consent requirement, and unused triggers or variables.
3. **Meta pixel + Conversions API.** Pixel events are paired with the server log, and a
   missing or mismatched `eventID` means Meta counts the conversion twice.
4. **Before / after.** The same funnel is captured again after the fixes, so the report shows
   what was fixed, what is still open and how health moved.

A model explains each finding in plain words, and code rejects any explanation that invents
facts. The result is a dashboard, a ranked fix list and a checklist grouped by where each
change happens. The same audit runs on any site from a small JSON funnel config.

**Live demo: https://sibrahimpa1.github.io/tracking-audit-agent/** (the buggy demo shop is at
[/shop/](https://sibrahimpa1.github.io/tracking-audit-agent/shop/index.html), the fixed one at
[/shop-fixed/](https://sibrahimpa1.github.io/tracking-audit-agent/shop-fixed/index.html))

This is an open-source MVP on synthetic data. The shop "Fernhill Goods", its GTM export and
its CAPI log are all made up. It contains no client code.

![Overview](docs/screenshots/overview.png)

## The service: monitoring, tickets and reconciliation

The audit also runs as a service (`trackaudit/service.py`, `trackaudit/platform/`), shown on the **Monitoring** and **Admin** pages over a week of nightly audits of the demo shop:

- **Nightly audits as jobs.** Every night a job walks the funnel and audits it; a browser timeout retries with backoff. Findings are compared with the night before by fingerprint (rule, step, event): what is new, what is gone, what came back.
- **Tickets that close themselves only when fixed.** Each finding is a ticket in the team's tracker (Jira here), synced by a job keyed by fingerprint, so a re-run never files a duplicate. A ticket closes only when a later audit stops seeing the problem, and reopens if it returns. An analyst can accept a known problem with a reason and an expiry date; it stays listed but stops alerting.
- **Regressions traced to a GTM version.** When a finding is new since last night, the service asks the GTM API which container versions were published between the two audits and names the likely cause in the Slack alert.
- **Daily reconciliation.** Every morning the shop's orders are compared with the purchases GA4 and Meta reported for the day before. A gap beyond the tolerance is flagged with its revenue effect and linked to the findings live that day.
- **Roles and a hash-chained audit log**, adapters with mocks (browser, GTM API, GA4 Data API, Meta, shop orders, Jira, Slack, Claude), **structured JSON logs**, SQLite for jobs and state, and a FastAPI service.

![Monitoring: health night by night, a regression traced to a GTM version, reconciliation](docs/screenshots/monitoring.png)

| Role | Can |
|---|---|
| Analyst | Run audits, accept known problems, run the reconciliation |
| Developer | Run audits (after a deploy) |
| Marketing lead | Read everything |
| Admin | Run audits and the reconciliation, manage the error queue and settings |

The service, with Docker:

```bash
cp .env.example .env                      # set SHOP_BASE and TALLY_TOKENS
python -m trackaudit token ines           # prints a token and its TALLY_TOKENS entry
docker compose up --build                 # API on http://localhost:8008/docs, plus the worker
```

The API and the worker share one SQLite file. The worker queues the nightly audit and runs the
jobs. The browser and Slack are connected; GTM, GA4, Meta, shop orders and Jira report themselves
as off until a client is added, and the parts that need them say so.

| Endpoint | What it does |
|---|---|
| `POST /api/audits/run`, `GET /api/runs` | Audit now; every run with what is new, gone and the GTM versions between |
| `GET /api/tickets`, `POST /api/tickets/{fingerprint}/accept` | One ticket per finding with its history; accept a known problem until a date |
| `POST /api/recon/run`, `GET /api/recon` | Orders against GA4 and Meta purchases |
| `GET /api/jobs`, `/api/errors`, `/api/audit`, `/api/logs`, `/api/health`; `POST /api/errors/{job}/retry\|drop`, `PUT /api/settings/{key}` | Admin |
| `GET /healthz`, `/readyz` | Liveness and readiness, without a token |

Security and reliability, each covered by a test in `tests/test_security.py`:

- Bearer tokens, stored as SHA-256 and compared in constant time. The service won't start without them.
- An audit can only open the shops on the operator's list, so the API can't be used to reach files or internal addresses.
- Personal data is masked before a finding is stored, sent to Slack or shown to the model.
- A job holds a lease. If its worker dies, another one takes over, and a late result can't overwrite the new one.
- An audit and the ticket jobs it creates are saved in one transaction. A ticket number is saved before Jira is called, so a retry reuses it.
- An accepted problem comes back as open on its end date.

## Run it

```bash
python -m trackaudit demo       # audit the recorded captures, print the fix list, build site/
python -m trackaudit live       # capture the demo shop in headless Chrome first, then audit
python -m pytest -q             # needs pytest; the audit itself is standard library only
```

Any site, from a funnel config (URLs plus clicks and fills per step; see `funnels/example.json`):

```bash
pip install playwright
python -m trackaudit.sitewalk funnels/example.json     # captures real GA4 /g/collect hits (consent from gcs) and Meta /tr requests
```

`demo` needs no browser and no API key. `live` needs a local Chrome or Chromium (set
`CHROME=/path` if it isn't found). `--base https://your-shop.example/` points the walker at
another deployment of the demo shop. Add `--claude` with `ANTHROPIC_API_KEY` set to have
Claude write the explanations. They still go through the same checks.

Check a container before publishing it, and reconcile orders one by one:

```bash
python -m trackaudit preview new-export.json --current live-export.json   # exit code 1 if it would break something
python -m trackaudit reconcile --orders orders.csv --ga4 ga4.csv          # one cause per difference, plus refund events for the duplicates
```

## How it works

```
headless Chrome walks the funnel → captures pushes, GA4 hits, consent state
   → rules in code vs tracking_plan.json → ranked findings with evidence
   → model explains each one, code checks the text → fix list + GTM checklist
```

- **Capture** (`walker.py`). Each funnel page is opened with `?audit=1`. That runs the page's
  scripted user actions (accept the cookie banner, add to cart, check out), then writes
  everything the page pushed and sent into the DOM. Chrome's `--dump-dom` reads it back, so no
  browser driver is needed. A test runs the live capture and checks that it matches the
  committed recording event for event. CI does the same with the runner's Chrome.
- **Rules** (`audit.py`). Every finding comes from code, with the evidence that triggered it:
  - **Naming:** non-GA4 names and near-misses of planned events (`addToCart` → `add_to_cart`).
  - **Coverage:** planned events that never fire on their step.
  - **Parameters:** required parameters present, numbers sent as numbers, ISO currency, and
    complete items.
  - **Duplicates:** once-per keys, such as one `purchase` per `transaction_id`.
  - **Personal data:** blocked parameter names, and email addresses found anywhere in a push.
    Values are masked in the report.
  - **Consent:** a GA4 hit sent while `analytics_storage` was not granted.

  Findings are ranked from critical (consent, personal data, double revenue) to low.
- **Explanations** (`explain.py`). The model writes 2–3 sentences for a marketing manager.
  Code accepts the text only if:
  - it names the event the finding is about;
  - it mentions no event that is neither planned nor captured;
  - every number in it appears in the finding;
  - it stays under 90 words.

  Otherwise the rule's own wording is shown, and the page says why the model's text was
  rejected. In the demo, one recorded explanation claims that "most stores see a 30% drop" and
  is rejected.
- **GTM container** (`gtm.py`). It reads a container export (`exportFormatVersion` 2) and
  checks tags, triggers and variables against the plan and against what the browser pushed.
  Each container finding names the browser finding it explains. For example, two GA4 tags
  sending `purchase` on the same trigger explain the double purchase, and a trigger waiting
  for `add_to_cart` while the site pushes `addToCart` explains why add-to-cart never reaches
  GA4.
- **Meta pixel + CAPI** (`capi.py`). It pairs each pixel event with the server event of the
  same name. Meta deduplicates only when the event IDs match, so a missing or different ID
  means the conversion is counted twice.
- **Before / after** (`compare.py`). `shop-fixed/` is the same shop after the fix list (eight
  bugs fixed, two left on purpose). Findings are matched on rule, step and event.
- **Any site** (`sitewalk.py`). Playwright follows a JSON funnel config. It records
  `dataLayer`, real GA4 hits, with consent read from the `gcs` parameter, and Meta pixel
  requests with their `eid`.
- **Replay** (`simulate.py`, `web/engine.js`). A recording keeps what the site did apart from what the
  tags sent, so any container can be run over it. The demo shop uses the same engine as its tag manager.
  Replaying each recorded visitor gives exactly the hits Chrome recorded, and a test checks that the
  Python and JavaScript versions agree on random drafts and damaged captures.
- **Consent by region** (`consent.py`). Both shops are recorded for 13 kinds of visitor (EEA, California,
  other US states; accept, analytics only, reject, no answer, Global Privacy Control). A leak is an event
  sent without permission, a loss is one held back although the region's rule allowed it.
- **Preview** (`preview.py`, `containers.py`). Compares what GA4 and Meta would receive before and after a
  container change, for every recorded visitor, and refuses changes that break something.
- **Ledger** (`ledger.py`). Matches every order to the purchases GA4 and Meta counted, in cents. Orders plus
  causes equal the reported total exactly.
- **Report** (`report.py`). It adds funnel coverage, a per-step event timeline and a fix
  checklist grouped by where each change happens.

![Plan vs what the page sent, with its GTM root cause](docs/screenshots/finding.png)

## The planted bugs

The demo shop has ten deliberate bugs, each marked with a `BUG` comment in `shop/`: eight in
the GA4 tracking and two in the Meta pixel. The GTM export has its own seeded issues. For the
GA4 part, the audit finds exactly those eight and nothing else. A test enforces this, and a
second test repairs all eight in the capture and expects a clean report with full health. The
two pixel bugs are caught by the Meta pixel + CAPI check, and they are gone in `shop-fixed/`.

| Severity | Step | Bug |
|---|---|---|
| critical | home | `page_view` sent before the visitor answers the cookie banner |
| critical | checkout | the customer's email inside `add_shipping_info` |
| critical | thank-you | `purchase` is sent twice for one order: an old GTM tag adds a second hit under another transaction ID |
| high | product | `addToCart` instead of `add_to_cart` |
| high | cart | `begin_checkout` without `currency` |
| high | checkout | `add_payment_info` never fires |
| medium | home | one item without `item_id` |
| medium | product | `view_item` value sent as a string |
| high | product | Meta `AddToCart` without an `eventID` (counted twice with CAPI) |
| critical | thank-you | Meta `Purchase` eventID differs from the server's `event_id` |

![Event timeline](docs/screenshots/timeline.png)

![Before and after](docs/screenshots/compare.png)

## Design choices

- **Code decides what is broken.** A tracking audit has to be repeatable and defensible in
  front of a developer. The model never finds problems; it only explains the ones the rules
  found, and its text is checked before anyone sees it.
- **A real browser, not a parser.** Tags fire on clicks, timers and load events. Reading HTML
  misses most of that. Running the page and reading what it actually pushed and sent catches
  the bugs that cost data.
- **Consent captured per hit.** Whether a hit is legal depends on the consent state at the
  moment it was sent, so every hit carries that state.
- **Browser and container together.** The browser shows what is broken, and the container
  shows why. Linking the two is where an audit saves a developer's time.
- **The plan is a file.** `tracking_plan.json` follows GA4's recommended ecommerce events.
  A client's own plan replaces it without touching code.
- **Evidence on every finding.** Each finding shows the exact push or hit that triggered it,
  so a developer can reproduce it in seconds.

## Layout

```
shop/, shop-fixed/         synthetic demo shop with the planted bugs, and after the fixes (tag.js mimics GTM, GA4, consent mode and the Meta pixel)
funnels/                   any-site funnel configs (demo-shop.json, example.json)
scripts/make_fixed_shop.py builds shop-fixed/ from shop/
trackaudit/walker.py       headless Chrome capture
trackaudit/audit.py        rules against the tracking plan
trackaudit/explain.py      model explanations and their checks
trackaudit/gtm.py          GTM container export check and root causes
trackaudit/capi.py         Meta pixel / Conversions API dedup check
trackaudit/compare.py      before / after
trackaudit/sitewalk.py     any-site walker (Playwright) and GA4 / Meta request parsing
trackaudit/report.py       funnel coverage, timeline and fix checklist
trackaudit/site.py         builds the static demo in site/
tracking_plan.json         the plan the audit checks against
recordings/                captures (before and after), GTM export, CAPI log, recorded explanations, expected findings
```

## License

MIT, see [LICENSE](LICENSE).
