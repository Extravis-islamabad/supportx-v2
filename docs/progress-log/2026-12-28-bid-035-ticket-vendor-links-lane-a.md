### 2026-12-28 — A ticket names the vendors and contracts it concerns (BID-035, lane A)

**Why.** BID-035's last piece: a ticket linked to a vendor or contract (handed from lane B, plan
approved by the coordinator 2026-12-28). Built on a branch; ready and queued after 8 Jan. **The
migration number (9035) is a placeholder**, booked at its turn.

**Changed.**
- **Migration 9035 (placeholder):** `work_item_vendors` and `work_item_contracts` beside the asset
  and CI link tables: IDs only (no foreign key to procurement, rule e), a unique live link per
  pair, RLS, actor audit, no DELETE for the app. The downgrade refuses while a link exists.
- **API:** `GET/POST/DELETE /{type}/{id}/vendors` and `/contracts` on incidents, requests,
  problems and changes (procurement feature; Idempotency-Key, If-Match). Linking needs the record's
  edit right and `vendors.view` / `contracts.view`; an inactive vendor is refused
  (`procurement.vendor_problem`), as is a contract the person may not see (`contract_refs`).
- **Reading:** a removed vendor or contract reads as removed, a contract the reader may not see as
  restricted: never a name, number or ID they shouldn't have, never a 404 on the record.
- **Procurement:** a new public read `vendor_refs` (name, active, gone; lane B's conditions), and a
  vendor linked to a live ticket can't be deleted (`register_vendor_usage`).
- **Events and live:** `work_items.vendor_link.changed` and `contract_link.changed` (IDs only),
  history lines ("Vendor", "Contract"), the record's staff channel only: the portal never shows
  them.
- **Merges** don't move these links, as they don't move asset or CI links today; the duplicate
  keeps them, readable.
- **Screens:** a "Vendors and contracts" panel after the CIs on incidents and requests, a tab on
  problems and changes; pickers only with the matching right; unlink asks first. Labels en/ar/ur.

**Tests.** DB: link and unlink with history and events, an inactive vendor refused, no rights
refused with a contract read as restricted, removed ones read as removed, a linked vendor not
deletable, the portal never shows them (record, API, channel), RLS, `vendor_refs` across batches;
the migration. Vitest: names and placeholders, linking, unlink with If-Match, no pickers without
rights.

**Not in this PR.** Counting linked tickets on vendor scorecards: lane B, through its existing
port, after this lands.
