### 2026-12-29 — "Assets by site", and type category and kind as groupings (BID-054, lane A)

**Why.** The bid QA code check found no built-in hardware report by site, and no way to group
assets by their type's category (IT / non-IT) or kind (asset, component, consumable). Moved to
lane A by the coordinator on 29 Dec.

**Changed.**
- Built-in report **Assets by site** (the asset source, by site, largest first).
- Asset report fields **Type category** and **Type kind**, labelled codes
  (`asset_type_category.*`, `asset_type_kind.*`), for grouping and filtering.
- **Migration 9054 (placeholder):** reports read product types only through 0234's tree view, so
  the view gains the type's category and kind at its end (its grants stay); down restores
  0234's view and grants it again. The fields read the view directly: the reporting role may not
  read `asset_product_types`, and the table swap reaches the list's predicate only.
- Labels en/ar/ur.

**Tests.** DB: assets by site count each site's; a report grouped by type category and kind runs
as the reporting role and says which labels name the codes; every asset built-in runs; 9054's view
columns up and down with the report grant kept.
