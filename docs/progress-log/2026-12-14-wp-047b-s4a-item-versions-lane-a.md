### 2026-12-14 — WP-047b S4a: catalogue item versions (REQ-CAT-025, lane A)

Plan `plans/lanea/wp-047b-s4-plan.md`, approved by the coordinator on 12-14 in the lower-risk
shape, with five conditions. Migration **0250**, provisionally on 0242; it is re-pointed to
main's head at its turn in the migration line.

**Shape.** The item row stays the live, published item, so requesters and every request path
(list, get, search, request again, raising) read it unchanged. A published item's edits wait in
`catalog_items.draft`, checked as a save of the working copy. Managers edit through
`GET /catalog/items/{id}/working`.

- **Publish** (`POST …/publish`, If-Match) runs the same update with the draft. Every save check
  runs on the merged item, so an invalid draft (for example, a group removed since) is refused
  and kept (condition 2). In the same write it clears the draft, bumps `published_version`, and
  keeps `catalog_item_versions` N+1 (the fields as field history keeps them).
- **Discard** (`POST …/discard`) drops the draft. **Restore** (`POST …/versions/{n}/restore`)
  writes the version's fields into the draft (AC3: nothing goes live until it is published).
- **Every go-live path keeps a version:** create as published, a status change to published, the
  schedule, and the starter catalogue.
- **Every write is If-Match** (condition 1). Each is audited (`catalog.item_published`,
  `…_draft_discarded`, `…_version_restored`) and evented (`service_catalog.item.version_changed`,
  plus the item change event) through the outbox (condition 3).
- **Requests.** `work_items.catalog_item_version` is set at submission from `RequestItem.version`.
  `item_decides`, `item_decides_with` and `requester_questions` read the item at that version
  (`item_at`), falling back to the live item for requests from before 0250. AC1: a v1 request
  keeps v1's form, approval and plan after v2.
- **Compare** (`GET …/versions/compare?from&to`; a pure domain diff) lists the questions and
  tasks (by key) and the stages (by position) that were added, removed or changed, plus the
  other fields that changed (AC2).
- **Migration 0250:** `draft`, `published_version`, the `catalog_item_versions` table (RLS,
  insert and read only, unique per item and number) and `work_items.catalog_item_version`. A
  per-tenant data step with `app.tenant_id` set (the 0023 pattern) writes version 1 of every
  published item. The downgrade refuses while a draft or a later version exists (condition 4).
- **Console.** The editor works on the working copy. An "unpublished changes" banner offers
  Publish and Discard, and a Versions tab offers the list, compare and restore (parts named by
  their labels, never by their keys). It stays live through the catalogue's own refresh.
  en/ar/ur, with the Arabic plural forms.

**Tests.**
- Domain: `test_versions_domain.py` (6).
- Static: `test_catalog_item_versions_fields.py`, which keeps the migration's field list equal to
  ITEM_FIELDS plus the status.
- DB: `tests/db/test_catalog_item_versions_api.py` (8). It covers draft then publish then the
  versions list; a requester never seeing a draft value in get, list or search (condition 5);
  two editors meeting a 409; discard; an invalid draft refused and kept; AC1; AC2 with AC3; and
  tenant privacy.
- Console: the banner's Publish sends If-Match and the Versions tab lists the live version.

**Known gap.** The portal's batch question-key filters (`requester_question_keys`,
`approver_question_keys`) still read the live item's questions. A question removed in a newer
version hides its old answer there. This is a follow-up.

**Found by the related suites (in the slot), and settled.**
- **D-184 and versions.** A changed answer re-takes the estimate "from the item as it is then"
  (D-184), so it is priced from the live item. The answers themselves are still checked against
  the request's own version (AC1). `restarts.py` passes the live item for the estimate only.
- **Tests that edited a published item and expected it live** now publish the edit first: the
  request-again "dropped" case (`test_request_raising_api.py`), the stages downgrade
  (`test_request_stages_api.py`) and the estimate (`test_item_price_api.py`). This is the AC3
  behaviour working, not a change to what those tests prove.
- The new version event was missing from the catalogue's `EVENTS` registry (every publish and
  discard was a 500); it is now registered.
