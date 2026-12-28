### 2026-12-29 — The asset's site on its record and edit form (BID-005, lane A)

**Why.** The bid QA code check found that an asset's own page showed its location but never its
site, and its Edit form had no site: the site could be set only in bulk, by receiving, by import
or by "An asset's site follows its owner".

**Changed.** The record's properties show **Site** (before Location; an empty one sits behind
"Add details"), and the Edit form has a site picker beside Location. The API already took
`site_id` on create and change; the save sends it only when it changed. Label en/ar/ur.

**Tests.** Vitest: the edit form offers the site; the "Add details" count counts it. A list test
in the same file timed out once under a load near 30 and passed alone (it doesn't touch this).
