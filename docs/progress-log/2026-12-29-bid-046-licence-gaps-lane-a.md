### 2026-12-29 — Licences: trash and restore, form fields, licence types admin (BID-046, lane A)

**Why.** The bid QA code check found three gaps on licences: no way to delete one on screen, no
owner, site, department or contract on the form (the API took them), and no screen for the
tenant's own licence types. Plan approved by the coordinator on 29 Dec, order: trash and restore,
then the fields, then the types; with the condition that a trashed licence appears in the trash
and restores with its seats intact.

**Step 1: trash and restore.**
- Main could trash a licence (refused while it holds seats or an upgrade names it) but had no
  trash and no restore. `GET /software/licences?trash=true` lists the trashed (software.manage);
  `POST /software/licences/{id}/restore` brings one back as it was: number, quantity, keys (still
  sealed), dates, order line. Refused in words while its title or licence type is gone, or the
  licence it upgrades is in the trash. Audited (`software.licence_restored`), field history
  ("restored"), the licence event with change "restored" (additive).
- No shared trash exists (each list keeps its own), so the Licences tab gains a Trash view with
  Restore; the licence dialog gains "Move to trash" with a confirmation naming its number.
- Labels en/ar/ur.

**Tests.** DB: trashed → listed → restored with the same number, quantity and keys, audited and
announced, not restorable twice; refused while the title or the type is gone; only software
managers see the trash or restore; another tenant sees and restores nothing. Vitest: the trash
view and restore, a refused restore in words, Move to trash with If-Match.

**Step 2: who and where.** The licence form gains a "Who and where" section: Owner (its help says
expiry reminders go to the owner), Department, Site or "Whole organisation", and Contract. The API
already took and checked them all. The list carries the owner's name (identity's own masking) and
the contract's number and name through procurement's port; a reader without `contracts.view`
gets "restricted", never its name or ID. Tests: DB (the owner by name, the contract restricted for
a software reader), Vitest (the owner by name, "Whole organisation" saved with no site).

**Step 3: licence types.** A "Licence types" tab beside the catalogue's own tabs on the Software
page (where manufacturers, categories and types already are; there is no separate admin page for
the catalogue): the built-in types read-only, the tenant's own added, changed (If-Match) and
removed with `software.configure`, a type in use refused in words; read-only without the right.
The API was already there (`/software/licence-types`). Tests: Vitest (words not codes, add, change
with If-Match, a refusal, read-only). E2e `licence-trash.spec.ts` (whole organisation, to the
trash, restored as it was) runs at PR time.
