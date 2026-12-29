### 2026-12-29 — A data-wipe record before disposing of a device that stores data (B9 data-wipe, D-257; lane B)

**Why.** Haider's addition to disposal approval (BID-053, D-232): a device that stores data needs
a record of how it was wiped before it is disposed of (D-257). Lane A's half says which product
types store data (`holds_data`, placeholder 9058); this is lane B's half: the record and the
check. **Migration 9013 is a placeholder**: it merges the two unmerged placeholders (0299, 9058)
for local tests and becomes linear when booked at its turn.

**Built.**
- `asset_disposal_wipes` (9013; RLS forced, every index tenant-first): the method (overwrite;
  cryptographic erase, degauss; physical destruction; vendor's service; other with a note), the
  day, who wiped it or (vendor's service) the vendor, the certificate (a file of the shared files
  service, new owner type `asset_disposal_wipe`), `consumed_at`. One live record per asset; the
  checks hold the method rules; the downgrade refuses while any record or certificate exists.
- The domain's rules (pure): the person for clear/purge/destroy, the vendor for a vendor's
  service, a note for other, never after today (the tenant's calendar), and the certificate
  required for the methods in one constant (`vendor_service` now; D-257 says it may become none).
- The service: record (Idempotency-Key), change and remove (If-Match), `assets.manage` on the
  asset as for a disposal; the person active in the tenant; the vendor through procurement's
  check (masked "Restricted" without `vendors.view`; a vendor a record names can't be deleted);
  the certificate the person's own draft or the record's own file, clean or not scanned. Each
  step: the event on the outbox (`assets.disposal_wipe.changed`, IDs and fields), the audit
  (`asset_disposal_wipe.recorded/changed/removed`), a line on the asset's history.
- **The check** sits in B9's one check (`disposal_requests.disposal_refusal`, called by
  `require_approval` inside `moves.move_asset`, by `move_quietly` and by the overdue-scan rule):
  after the approval, a device whose type stores data (read now, up the tree) with no live record
  is refused `asset_disposal_wipe_required`; the scan rule skips it (`wipe_required`). An
  approved request stays approved; its completion checks. At the move into disposed the record
  is used up and the history says which wipe was used (its method); a type that stores no data
  disposes as before, with no extra line.
- API: `GET/POST/PUT/DELETE /api/v1/assets/{asset_id}/disposal-wipe`; B9's card GET gains
  `wipe_required`. Route-permission map regenerated.
- Console: the asset page's "Data wipe" section (the record, or why Dispose waits and "Record the
  data wipe"), the form (methods grouped clear/purge/destroy/other ways, the person or the vendor,
  the note for other, the certificate uploaded as a draft and linked once checked), Dispose off
  with the reason in words (the one-step action and an approved request's Dispose), live on the
  asset's channel; the history lines. Labels en/ar/ur.

**Not built.** The disposal report column: no asset disposal report or reporting source exists
yet to add "Data wipe method" to.

**Tests.** Unit: the domain rules (13). Vitest: the section (needed or not), Dispose off with
its reason (one step and an approved request), the form per method, the record with a masked
vendor, live, Arabic RTL without codes (10); the history lines. DB (written, run under the
machine gate): each method's rules, every path refused for a type or ancestor that stores data,
not for one that doesn't, the record used up with its history, the flag changed after approval,
If-Match, audit, a masked vendor, the certificate's rules, RLS; 9013 up/down/up and its refused
downgrade.
