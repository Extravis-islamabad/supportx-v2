### 2026-12-29 — Money in rows held for review is masked on the server (lane A, security)

**Why.** Found while building the review screen (BID-047): a row an asset import holds for a
person (D-246, #1108) keeps the file's values, and the assets target's `review_for` masked only
the assets the row names, not those values. Anyone who reads a run (its actor, or anyone with
`assets.manage` at scope `all`, which covers every discovery source's run) could read a held
row's purchase price, tax or unit cost without `assets.view_financials`: through the rows list
and through the answer to a decision. Split out of the review screen as its own fix, on the
coordinator's instruction (before 2 Jan; lane B reviews).

**Changed.**
- `assets/service/import_target.py`: `review_for` drops money (the record's MONEY_FIELDS plus a
  consumable's unit cost) from a held row's values for a reader without `view_financials`, and
  names what it dropped in `hidden`. Absent, never 0.
- `system/service/imports.py`: `review_shown()` gives one row's payload as the reader may see it,
  through the same `review_for`, never written back. `POST …/rows/{id}/decision` answers with it,
  so the decision's answer carries no more than the list. The stored row keeps the file's values
  (a decision applies them as the file had them).

**Tests.** DB: the admin reads the price; an asset manager at scope `all` without
`view_financials` gets no money value and `hidden`; the same run as a discovery source's (a
system actor, scheduled) is masked too; the decision's answer is masked while the stored row
keeps the price.
