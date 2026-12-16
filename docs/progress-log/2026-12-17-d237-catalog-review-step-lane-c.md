### 2026-12-17 — D-237: a catalogue item may skip "Check your request" (lane C)

D-237 point 1: #976's review step can be turned off per item, for very simple ones. It's on by
default. Lane A's three conditions (catalog):

- **Migration 0274:** `catalog_items.review_step`, NOT NULL, server default true. Expand only.
  The downgrade refuses per tenant while an item has the step off (rule 5h, as 0261).
- **In `ITEM_FIELDS`,** so it's in the draft and every published snapshot (ADR-049). A version
  kept before 0274 has no key and reads the value it had then (on), never today's live value
  (lane A's note). `domain/versions.LATER_DEFAULTS` holds this, used by `item_at_version`,
  compare and restore. The 0250 fields test now names the fields added after 0250
  (`AFTER_0250`), since a merged migration is never edited.
- **Presentation only.** The API field says so, and the server checks a request the same either
  way (a test raises one with the step off).
- **Portal:** with the step off, Send ("Send the request") sends at once. An item without the
  field reviews.
- **Console:** a switch beside "asks when needed".
- **Tests:**
  - the old-snapshot DB test (reads on; turning it off waits for publish; the published value
    reaches requesters; restoring the old version brings back on);
  - a unit test of `with_later_defaults`;
  - portal and console Vitest.
