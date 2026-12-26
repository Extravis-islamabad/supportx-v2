### 2026-12-26 — An asset held by a location (BID-011, lane A, L-b)

**Why.** BID-011 (WP-065) allocates an asset to a department, a person or a location, one by one
or in bulk. Main had only person, department and parent-asset holders. This is the location
work's second PR (L-b), after L-a (#1118, building/floor/room).

**Changed.**
- **Migration 0294:**
  - `assets.held_at_site_id`, indexed;
  - `asset_assignments.holder_kind` gains `location` (the CHECK is rewritten from 0111's list);
  - the downgrade refuses while any asset is held by a location.
- **assets:**
  - a holder of kind `location` is a live site, with an optional building, floor and room;
  - it puts the asset at that site, and in use when it was in stock (REQ-AST-015);
  - it records a holding like any other;
  - a building, floor or room with another kind is refused;
  - a move within the same location changes the asset's fields and keeps its one holding;
  - bulk assign takes a location the same way, and `held-by` lists what a location holds.
- **Console:**
  - the holder dialog and bulk assign get "Location" (a site picker, plus building, floor and
    room);
  - the holder shows as the site and where in it, and the holder history names the site;
  - labels in en, ar and ur.

**Tests.**
- DB:
  - held at a site and where in it, in use, the holding, held-by;
  - a move within the location keeps one holding;
  - a place only with a location, and only a live site;
  - migration 0294's downgrade refuses while one is held.
- Domain: a location is a holder and puts a stocked asset to use; bulk takes a place only with a
  location.
- Vitest: the bulk payload.
