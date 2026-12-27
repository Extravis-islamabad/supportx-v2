### 2026-12-26 — Stock reports: below minimum, and by product and site (VMQA-87, lane A)

**Why.** VMQA-87 (HIGH, blocks BID-029 and part of BID-028): no built-in report covered stock,
though the bid promises low-stock alerts and reports. No stock report source existed, and the
reporting role could not read the stock tables.

**Changed.**
- **Migration 0295 (grant only):** supportx_report may SELECT the columns the new source reads,
  on exactly three tables: the consumables, their stock rows and the minimum-stock rules.
  - Barcodes, vendors, unit costs, comments, a stock row's location and a rule's people to notify
    are never granted.
  - No table, column, index or policy changes; RLS stays as it is.
  - The downgrade revokes the grants.
- **assets, `stock_reporting.py`:** a `consumable_stock` source.
  - One row per consumable and site, scoped like the stock list (`visible_stock`).
  - Fields: product, site, quantity, the minimum and "below minimum".
  - The minimum is the product's own rule for the site, else for all sites; a rule on a product
    type is covered by the stock row's low flag once stock has moved.
- **analytics:**
  - measures: count and quantity;
  - built-ins "Stock below minimum" and "Stock by product and site", plus "Assets by product and
    state" on the asset source;
  - the source is not about people.
- **Console:** the source's fields are offered, and its reports sit in the Assets tab. Labels in
  en, ar and ur.

**Tests.**
- DB:
  - the levels by product and site;
  - below minimum (a site rule, an all-sites rule, none);
  - another tenant's report never shows this tenant's stock;
  - the hardware built-in runs;
  - migration 0295 grants exactly those columns and takes them back.
- Unit: every entity is decided on people, and every built-in is filed.
