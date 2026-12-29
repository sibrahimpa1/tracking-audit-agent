# Gaps found on 2026-12-29

What the audit of this repo found, measured against what a team would expect from a tracking monitor.

| Gap | Status |
|---|---|
| The console runs on the demo week only. The service has an API and no screens. | Open. Every screen's data has an endpoint; serving the console on it comes next |
| A container change ends at the preview. Nobody reviews it, and nothing connects it to what goes live. | Open |
| A version published outside the process is noticed the next night. | Open |
| Purchases sent twice, or not at all, are noticed the next morning. | Open |
| The tracking plan is a file in the repo. A recording of another shop is checked against the demo plan. | Open |
| Nightly audits cover one kind of visitor. Consent leaks for the others show only in the demo. | Open |
| GTM, GA4, Jira and shop orders are mocks with no client behind them. | Open |
| Reconciliation needs Meta to be connected. | Open |
| The audit log has a hash chain, but the table can be edited. | Open |
| Migrations can only add columns. | Open |
| No request limit, paging or filters. Tickets can't be exported. | Open |
| No webhooks in or out. | Open |
| One shop per service. | Open. Run one service per shop; the store has no tenant column |
| Meta purchases by event ID can't be read from Meta's API. | Open. Order-level Meta figures need an export |
| Nobody signs in with SSO; people are a fixed list with API tokens. | Open |
