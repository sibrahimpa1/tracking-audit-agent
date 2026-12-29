# Tally

Tally audits GA4, GTM and Meta tracking on an online shop. It walks the funnel in a real browser, records every `dataLayer` push, GA4 hit and pixel event with the consent state at that moment, and checks them against a tracking plan. It then replays the same visits through any GTM container, so you see what a change breaks before you publish it.

**[Open the live demo](https://sibrahimpa1.github.io/tracking-audit-agent/)**

![Tracking health over a week, with the GTM releases that moved it](docs/screenshots/overview.png)

An open-source MVP. The shop "Fernhill Goods", its orders and its containers are made up.

## What it does

- **Event flow.** What the site pushed, the tag that reacted and what GA4 or Meta received, page by page, with pass or fail on each path. Any step opens its payload next to the plan.
- **Your own site.** Export a HAR file from the browser's DevTools after a test purchase and drop it on the page. Tally rebuilds the visit from the GA4 and Meta requests and finds pixels that fired after a refusal, hits sent twice, personal data in page addresses, and an order that GA4 and Meta got with different values. The file stays in the browser.
- **Consent.** Visitors from the EEA, California and other US states, with every banner answer and Global Privacy Control. A leak is an event sent without permission. A loss is an event held back although the region's rule allowed it.
- **Container.** Edit a GTM container, or open an export, and see the effect at once: issues fixed and introduced, leaks, and purchases per 100 orders. The draft downloads as a GTM import file.
- **Changes.** A change to the container is sent for review with its replay attached. Someone other than the author approves it, and one that breaks something can't be approved. Tally then compares every version that goes live in GTM with what was approved. A version nobody reviewed is replayed at once and reported with what it breaks.
- **Tracking plan.** Edit events, pages and parameters, and see what the last audit would have flagged or cleared under the new plan before you save a version. For a site without a plan, Tally drafts one from a recorded visit and leaves personal data out.
- **Purchase watch.** GA4 purchases are compared with orders every half hour. A sequential test tells a real break from a quiet hour, and names the GTM version that went live just before.
- **Revenue.** Every order matched to the purchases GA4 and Meta counted. The difference splits into causes that add up to the cent, and duplicates export as GA4 refund events.
- **Tickets.** Nightly audits, tickets that close only when the problem is gone, and regressions traced to the GTM version that caused them.

![Each event from the site through its tag to GA4 or Meta](docs/screenshots/session.png)

![A recorded visit (synthetic sample), page by page, with what went wrong](docs/screenshots/recording.png)

![A container change that would double purchases](docs/screenshots/container.png)

![A change waits for approval, next to the versions published in GTM](docs/screenshots/changes.png)

![Editing the tracking plan shows its effect on the last audit](docs/screenshots/plan.png)

![Purchases against orders, with the two times GA4 counted double](docs/screenshots/watch.png)

![Orders against GA4, split by cause](docs/screenshots/revenue.png)

![Consent by region and banner answer](docs/screenshots/consent.png)

## Run it

The audit needs only Python 3.9 or later.

```bash
python -m trackaudit demo                 # audit the recordings and build site/
python -m trackaudit live                 # record the demo shop in headless Chrome first
python -m trackaudit preview new.json --current live.json          # exit code 1 if the change breaks something
python -m trackaudit har samples/fernhill.har                      # audit a recording of any site; exit code 1 on a critical problem
python -m trackaudit plan samples/fernhill.har --plan plan.json     # draft a tracking plan from a recording
python -m trackaudit reconcile --orders orders.csv --ga4 ga4.csv   # one cause per difference
python -m pytest -q                       # needs pytest; the browser tests also need playwright and Chrome
```

For a recording, `--plan` takes your own tracking plan with page addresses as steps, and `POST /api/har` audits one over the API with the plan saved there. To walk another site automatically, describe its funnel in JSON (see `funnels/example.json`):

```bash
pip install playwright
python -m trackaudit.sitewalk funnels/example.json
```

Add `--claude` with `ANTHROPIC_API_KEY` set to have Claude write the explanations. The demo uses sample ones.

The service (API and worker):

```bash
cp .env.example .env                      # set SHOP_BASE and TALLY_TOKENS
python -m trackaudit token ines           # prints a token and its TALLY_TOKENS entry
docker compose up --build                 # http://localhost:8008/docs
```

Each integration turns on when its settings are in `.env`: GTM and GA4 (read-only, one Google service account), your shop's orders as JSON, Jira, Slack and a webhook of your own. A pipeline can report a release, and the audit runs right away:

```bash
body='{"id":"deploy-4711","type":"site.released","ref":"v2.4.1"}'; t=$(date +%s)
sig=$(printf '%s.%s' "$t" "$body" | openssl dgst -sha256 -hmac "$TALLY_HOOK_SECRET" | sed 's/.* //')
curl -H "Tally-Signature: t=$t,v1=$sig" -d "$body" http://localhost:8008/api/hooks/release
```

Outgoing webhooks carry the same signature and an ID that stays the same when a delivery is repeated.

## How it works

```
site in Chrome → recording (pushes, clicks, consent) → replay through a container → hits
                                                                                    ↓
                  tracking plan + consent rule per region + server log → findings → tickets
```

- **Recordings are independent of the container.** What the site did is stored apart from what the tags sent. That is what lets one recording answer questions about any container.
- **One engine, checked three ways.** `simulate.py` and `web/engine.js` run GTM's triggers, variables and consent checks. The demo shop uses the engine as its tag manager. Tests check that a replay gives exactly the hits Chrome recorded, and that both versions agree on random drafts and damaged recordings.
- **Code finds the problems, the model only explains them.** An explanation is shown only if it names the right event, mentions no unknown event and uses no number that isn't in the finding.
- **Containers are compared by what they do.** GTM renumbers what it imports, so an approved change is recognised in a live version by a hash that ignores IDs, order and notes.
- **The purchase watch is a CUSUM test.** Two sums collect evidence for too many and too few purchases. The tests run two simulated years of normal days without a false alarm, and find doubled or missing purchases within a day in a small shop.
- **Money is counted in cents.** Orders plus causes always equal the reported total. A purchase that matches no order is listed as its own cause.

## Security and reliability

- The API takes bearer tokens, stores only their SHA-256 and won't start without them. Four roles limit who can do what, and refusals go to a hash-chained audit log. The database refuses to change or delete its entries.
- An audit opens only the shops on the operator's list, so the API can't be used to reach files or internal addresses.
- A HAR file can hold cookies and tokens. Tally reads only the GA4 and Meta requests in it and stores none of it; the API logs the site, the score and the number of findings.
- Personal data is masked before a finding is stored, sent to Slack or given to the model.
- Webhooks are signed both ways. An old or repeated delivery does nothing.
- Requests are limited per person, and wrong tokens per address.
- Jobs hold a lease. If a worker dies, another takes over, and a late result can't overwrite the new one.
- The page loads nothing from other hosts, and its content policy allows only its own two scripts and the font inside the file. An export opened in the page stays in the browser.
- CSV exports neutralise spreadsheet formulas.

## The planted bugs

| Severity | Step | Bug | Where |
|---|---|---|---|
| critical | home | `page_view` sent before the visitor answers the banner | GTM |
| critical | checkout | the customer's email in `add_shipping_info` | site and GTM |
| critical | thank-you | `purchase` sent twice, the second time under another transaction ID | GTM |
| critical | thank-you | Meta `Purchase` has a different event ID in the browser and on the server | site |
| high | product | `addToCart` instead of `add_to_cart` | site |
| high | cart | `begin_checkout` without `currency` | site |
| high | checkout | `add_payment_info` never fires | site and GTM |
| high | product | Meta `AddToCart` without an event ID | site |
| medium | home | an item without `item_id` | site |
| medium | product | `view_item` value sent as text | site |

A test checks that the audit finds these and nothing else. `shop-fixed/` has all but two repaired.

## Limits

- The replay covers GA4 event and Google tags, custom HTML pixels, custom event and page triggers, data layer variables and consent settings. Anything else in a container is listed as not replayed, and a change that adds such a part is never called safe.
- Consent is basic mode: a denied tag sends nothing. Cookieless pings are not modelled.
- A HAR shows what left the browser, not the data layer or the server's events. It needs GA4 requests that end in `/g/collect`, on Google's address or your own. Whether ads were refused is read from the consent state in the GA4 hits around a pixel event, so a site without consent mode gets no verdict on that. The demo plan's parameters apply unless you pass your own.
- The visitor mix and region rules are defaults for the demo. They are not legal advice.
- Every integration is a mock in the demo. The clients for GTM, GA4, shop orders, Jira and webhooks are tested against a fake transport and have not run on real accounts. Meta has no client: its order-level figures need an export, and reconciliation works without it.
- The console runs on the demo week. The service has an endpoint for the data on every screen, but doesn't serve the console yet.
- One shop per service, and people are a fixed list with API tokens.

MIT, see [LICENSE](LICENSE). The Manrope font is under the SIL Open Font License and the Lucide icons are under ISC.
