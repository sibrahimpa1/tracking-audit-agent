# Tracking audit agent: find broken, missing and duplicate GA4 events before they cost you data

This agent walks a shop's funnel in headless Chrome, from the home page through the cookie
banner, add to cart, checkout and the thank-you page. On every step it captures each
`dataLayer` push and each GA4 hit, together with the consent state at the moment the hit was
sent. Code then checks all of it against the tracking plan and finds:

- misnamed and missing events;
- missing or wrongly typed parameters and incomplete items;
- a purchase counted twice;
- personal data in event parameters;
- hits sent before consent.

A model explains each finding in plain words, and code rejects any explanation that invents
facts. The result is a ranked fix list and a GTM change checklist.

**Live demo: https://sibrahimpa1.github.io/tracking-audit-agent/** (the buggy demo shop is at
[/shop/](https://sibrahimpa1.github.io/tracking-audit-agent/shop/index.html))

This is an open-source MVP on synthetic data. The shop "Fernhill Goods" is made up and sells
nothing. It contains no client code.

![Report](docs/screenshots/report.png)

## Run it

```bash
python -m trackaudit demo       # audit the recorded captures, print the fix list, build site/
python -m trackaudit live       # capture the demo shop in headless Chrome first, then audit
python -m pytest -q             # needs pytest; the audit itself is standard library only
```

`demo` needs no browser and no API key. `live` needs a local Chrome or Chromium (set
`CHROME=/path` if it isn't found). `--base https://your-shop.example/` points the walker at
another deployment of the demo shop. Add `--claude` with `ANTHROPIC_API_KEY` set to have
Claude write the explanations. They still go through the same checks.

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
- **Report** (`report.py`). It adds funnel coverage (planned and fired events per step, and
  hits sent without consent) and a GTM checklist grouped by where each change happens.

![A rejected model explanation](docs/screenshots/finding-F-06.png)

## The eight planted bugs

The demo shop has eight deliberate bugs, each marked with a `BUG` comment in `shop/`. The
audit finds exactly these eight and nothing else. A test enforces this, and a second test
repairs all eight in the capture and expects a clean report with full health.

| Severity | Step | Bug |
|---|---|---|
| critical | home | `page_view` sent before the visitor answers the cookie banner |
| critical | checkout | the customer's email inside `add_shipping_info` |
| critical | thank-you | `purchase` fires twice for the same order |
| high | product | `addToCart` instead of `add_to_cart` |
| high | cart | `begin_checkout` without `currency` |
| high | checkout | `add_payment_info` never fires |
| medium | home | one item without `item_id` |
| medium | product | `view_item` value sent as a string |

![Funnel coverage](docs/screenshots/funnel.png)

## Design choices

- **Code decides what is broken.** A tracking audit has to be repeatable and defensible in
  front of a developer. The model never finds problems; it only explains the ones the rules
  found, and its text is checked before anyone sees it.
- **A real browser, not a parser.** Tags fire on clicks, timers and load events. Reading HTML
  misses most of that. Running the page and reading what it actually pushed and sent catches
  the bugs that cost data.
- **Consent captured per hit.** Whether a hit is legal depends on the consent state at the
  moment it was sent, so every hit carries that state.
- **The plan is a file.** `tracking_plan.json` follows GA4's recommended ecommerce events.
  A client's own plan replaces it without touching code.
- **Evidence on every finding.** Each finding shows the exact push or hit that triggered it,
  so a developer can reproduce it in seconds.

## Layout

```
shop/                      synthetic demo shop with the planted bugs (tag.js mimics GTM + GA4 + consent mode)
trackaudit/walker.py       headless Chrome capture
trackaudit/audit.py        rules against the tracking plan
trackaudit/explain.py      model explanations and their checks
trackaudit/report.py       funnel coverage and GTM checklist
trackaudit/site.py         builds the static demo in site/
tracking_plan.json         the plan the audit checks against
recordings/                captures, recorded explanations, expected findings
```

## License

MIT, see [LICENSE](LICENSE).
