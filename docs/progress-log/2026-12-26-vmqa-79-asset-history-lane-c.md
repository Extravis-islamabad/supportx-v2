### 2026-12-26 — An asset's history says what changed, by name, in order (VMQA-79, lane C)

VMQA-79 (BID-009, "full history of owner, stage, location and detail changes"): the asset's
History showed only which field changed, entries of one save sat oldest first inside it (a 17:58
entry between 14:59 ones on the VM), and an automatic change read "Sana Malik · by the system".

## What changed
- **API** (`assets/api/records.py`): each history line carries `old_name` / `new_name` for an ID
  field: holder (person), department, site, group, vendor, product, parent asset (only one the
  reader may see), cost centre. States and product types are named in the console, in the
  reader's language, from the lists the page has.
- **Order** (`shared/history.history_page`): newest first inside a version too. Scans, raised
  records and a rule's moves are saved without bumping the version; they now sit where they
  happened. The version cursor is unchanged. Announcements, CMDB, knowledge and automation use the
  same page and get the same order.
- **Console** (`historyLine.ts`, AssetPage): one line per change, "Holder: Sana Malik → Bilal
  Ahmed", "Location set to Floor 3", "State: In stock → In use"; days and amounts as the app
  writes them; hidden money, long text and custom fields say only that they changed; an empty
  value reads "Not set", an unnamed one "Not shown to you", never an ID. An automatic change a
  person's save set off reads "by the system, after Sana Malik's change". Labels en/ar/ur.

## Tests
- DB: history names the site and reads newest first (a scan shares the save's version); assets,
  scans, holders, moves, announcements, CMDB, knowledge review and assignment: 114.
- Vitest: historyLine 5 cases; asset pages 159.
