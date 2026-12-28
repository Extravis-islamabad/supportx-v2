### 2026-12-29 — Software licences in reports (BID-058, PR 2 of lane B's plan; lane A)

**Why.** BID-058's reports need software licences; lane B's plan
(~/Extravis/plans/laneb/bid-058-report-sources-plan.md, PR 2) put the source in assets, built by
lane A on the coordinator's call (29 Dec), reviewed by lane B. **Migration 9012 is a
placeholder**, booked at its turn.

**Changed.**
- **Source `software_licence`** (`software.view`; the licences list's rows): title, maker,
  category, type, licence type, kind, name, option, org-wide, site, department, owner, cost
  centre, vendor, acquired and end dates, renewal; every reference named, never an ID.
- **Seats:** bought (quantity), **allocated** (live allocations to a live installation or to a
  person; never "used", so a report never disagrees with Compliance) and **free** (bought minus
  allocated, never below 0; unlimited licences have none).
- **Money** (`assets.view_financials` only): the purchase cost in the base currency only (no
  rates stored, D-253); other-currency and unpriced licences are left out of the sum and counted.
  Withheld without the right, so a definition naming it is refused.
- **Keys never:** 9012 grants the reporting role only the columns the source reads; keys, key
  count, receipt key and description are never granted.
- **Ready-made:** "Licences ending in the next 90 days", "Seats allocated by title", "Licences
  by type and kind" (Assets folder).
- **Live:** a `software` live list (one channel for any software reader), fed by licence,
  installation and allocation changes (IDs only), so licence reports refresh (rule c).
- Labels en/ar/ur; the console offers the source's own fields and files it under Assets.

**Tests.** DB: seats per title (5 bought, 2 allocated, 3 free; named); the cost counts the base
currency only and is refused for a reader without the money right (who still counts); key
columns refused; the three ready-made reports run; a licence change reaches the live list;
9012's column grants up and down; every source readable by the reporting role. Analytics units
and report label tests.
