# Gaps found on 2026-12-29

What the audit of this repo found, measured against what a team would expect from a tracking monitor. The status is kept up to date.

| Gap | Status |
|---|---|
| The console runs on the demo week only. The service has an API and no screens. | Open. Every screen's data has an endpoint; serving the console on it comes next |
| A container change ends at the preview. Nobody reviews it, and nothing connects it to what goes live. | Closed: change requests, a second person, release matching |
| A version published outside the process is noticed the next night. | Closed: release guard |
| Purchases sent twice, or not at all, are noticed the next morning. | Closed: purchase watch, every half hour |
| The tracking plan is a file in the repo. A recording of another shop is checked against the demo plan. | Closed: plan versions with an impact check, and a plan drafted from a recording |
| Nightly audits cover one kind of visitor. Consent leaks for the others show only in the demo. | Closed: every visitor is recorded and judged at night |
| GTM, GA4, Jira and shop orders are mocks with no client behind them. | Closed: clients with tests against a fake transport. Not run on real accounts |
| Reconciliation needs Meta to be connected. | Closed: Meta is optional |
| The audit log has a hash chain, but the table can be edited. | Closed: triggers refuse updates and deletes |
| Migrations can only add columns. | Closed: numbered steps |
| No request limit, paging or filters. Tickets can't be exported. | Closed |
| No webhooks in or out. | Closed: signed both ways, a delivery counts once |
| One shop per service. | Open. Run one service per shop; the store has no tenant column |
| Meta purchases by event ID can't be read from Meta's API. | Open. Order-level Meta figures need an export |
| Nobody signs in with SSO; people are a fixed list with API tokens. | Open |
