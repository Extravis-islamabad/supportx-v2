### 2026-12-29 — A ready-made Stock and inventory dashboard, one stockroom by its site (BID-056, lane A)

**Why.** Lane B's bid QA script found no stock dashboard: the stock reports (#1123) could be added
as widgets one by one, and "a dashboard per stockroom" was unconfirmed and untested in a browser.
Landing after 9 Jan.

**Changed.**
- A built-in dashboard, "Stock and inventory" (`stock`): key numbers for consumables below their
  minimum, units in stock and assets, then the stock below minimum, stock by product and site, and
  assets by product and state.
- Three key-number widgets in the catalogue (`stock_below_minimum_count`, `stock_units_total`,
  `assets_total`), so any dashboard can add them.
- One stockroom: the filter bar's site already narrows every widget whose source has a site, and
  both the stock and the asset sources do. Picking a site shows that site only; nothing new needed.
- Labels in en, ar and ur.

**Tests.** DB: the key numbers across sites and at each site with the site filter added as the
console adds it, and the dashboard offered with its widgets; the catalogue, stock report and
dashboards API suites pass. e2e (`stock-dashboard.spec.ts`, read-only): the dashboard opens with
its six widgets, and picking a site makes the stock tiles ask again narrowed to it; run with the PR.
