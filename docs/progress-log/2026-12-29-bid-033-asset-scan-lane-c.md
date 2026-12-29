### 2026-12-29 — BID-033: find an asset with the phone camera (lane C)

Lane A's BID-033 read: the camera reader existed only in purchasing's receive screens; nothing in
the console read a tag or barcode, and the audit's scan box was typing only. Plan approved 12-28
with the coordinator's three conditions and lane A's matcher rule. On the backup branch
`backup/bid-033-asset-scan`; PR after 9 Jan.

## What changed
- **One matcher (assets service, lane A's rule):** `assets_by_code` / `asset_by_code`. A label's
  link or an ID names that asset if visible; else an exact tag wins outright; else serial or
  barcode over the assets the reader may see (the scope inside the query). "None" and "not
  yours to see" are the same 404 `asset_not_found`. The audit's scan box uses it instead of its
  own first-match query.
- **Lookup:** `GET /api/v1/assets/lookup?code=` (assets.view): every visible match for a shared
  serial or barcode (up to 20, by tag). Read only.
- **Audit scan:** a code two visible assets share is refused, `asset_code_ambiguous` ("mark the
  right one by hand"), never marking the first.
- **Find by scan page** (`/assets/scan`, from "Find by scan" on the assets list): the shared
  scan field (camera, handheld scanner, or typed + Enter). One match opens the asset; several
  ask which; none says so in words. Phone first, one column.
- **Audit scan box:** a camera button beside the code field (the shared lazy reader,
  `ScanCamera`); each code read marks as Enter does, one after another until closed.

- **Lane A's review (12-29):** a bare UUID that names no visible asset falls through to the
  tag and serial search (vendors print GUID serials and barcodes); a link stays strict.
  Behaviour change for the PR text: the audit scan now asks for assets.view first, so an auditor
  without it gets 403 where it was 404 (they could never scan before either).

## Tests
- DB: link, ID, tag, serial, barcode, ignoring case; a GUID-shaped serial found by it; a tag beats another's serial and barcode;
  a shared code lists both and the audit scan refuses it; an invisible asset never counts,
  hides or joins the list, and its tag or link is the same 404 as nothing; another tenant 404;
  no asset right 403. The audit scan tests stay green.
- Console: the page opens one, asks which of several, says "not found" in words; the audit
  box's camera button opens the reader (with its fallback message where there is no camera).

## QA note
- The camera needs a secure page on a phone: test on the HTTPS install (or localhost on a
  desk). Over plain http the page says so and typing or a handheld scanner still works.

## Not done (said to the coordinator)
- No separate phone-menu entry: the menu is one list for desk and phone, so the page is reached
  from the assets list's "Find by scan" button, which stays in sight on a phone.
