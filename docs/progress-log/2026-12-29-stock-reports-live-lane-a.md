### 2026-12-29 — Stock reports refresh live (lane A)

**Why.** Rule c: everything on screen updates live. A report refreshes on its source's live list
(its `list_path`), and the stock source's was "assets/consumables", which names no live list (a
channel key can't hold "/"): stock reports never refreshed. Found while building BID-058's
licence source; approved by Haider (via the coordinator) to land before 2 Jan.

**Changed.**
- A `consumables` live list (assets.view; one channel for every holder: its messages name only
  consumables, which are tenant-wide and were already on the tenant channel).
- Stock and consumable changes publish there too, the consumable's ID only.
- The stock source's `list_path` is "consumables". It still drills by cell; the console's
  /assets/consumables pages are untouched. Lane C's drill-list test lists the new path (lane C OK).
- No migration.

**Tests.** DB: a stock movement publishes on the tenant channel and the consumables list, IDs
only; an assets viewer gets the channel from /realtime/lists/consumables and its token, a person
without the right gets neither. Vitest: an open stock report runs again when the channel speaks.
Stock API 11, stock reports 3, report and realtime units.

**Review follow-up (lane B).** A minimum-stock rule change now also publishes on the consumables
list (no IDs), keeping the catalogue publication: an open stock report's rows read each minimum
and "below minimum" from the rule, so it reruns when a minimum changes, not only when stock next
moves. The DB test routes a rule's event and asserts both publications (11 passed).
