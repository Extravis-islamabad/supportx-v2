### 2026-12-29 — Rows to review on screen, and "Recently discovered" (BID-047, lane A)

**Why.** The bid QA code check found that rows an asset import holds for a person (D-246) could
be decided only through the API: the import sources page showed "N to review" and nothing more.
And the assets list's "Recently discovered" view never listed what a discovery source brought
in, while its notice said discovery wasn't set up. Plan approved by the coordinator on 29 Dec,
with two notes (money hidden by the server; no bulk decisions yet).

**Changed.**
- **Rows to review** (`/admin/import-sources/runs/{run}/review`, opened from a run's "Review
  rows" on Import sources): each held row with why (a labelled code), what it says under the
  column labels, the assets it names with their role, and how many rows remain. With
  `assets.manage`: add as new, apply to an asset (a serial conflict only to the asset holding
  the serial, as the server rules), or leave out; If-Match on the row; a refusal or a decision
  someone made first reads as words. Without it the page is read only. Live through
  `discovery.sources_changed`, as the sources page is.
- **Money in a held row** follows the record's rules: the assets import target drops the price,
  tax, unit cost and depreciation settings for a reader without `assets.view_financials`, on
  the server, and names them in `hidden`; the page says costs are hidden.
- **Recently discovered:** a run from a discovery source (anything but a person's upload) gives
  the assets it brings the serial it reported as their discovered serial (only where none is
  set yet), so the view lists them. The notice now says what the view lists.
- Labels en/ar/ur (the page, the row states, the notice).

**Not in this step.** Bulk accept/reject: a follow-up after 30 Jan (the coordinator).

**Tests.** DB: a reader without `view_financials` gets no money in a held row and is told what
was hidden, while the admin sees the price; a REST pull's new asset is recently discovered and an
upload's is not. Vitest (5): reasons and values in words, how many remain, the merge target
limited, If-Match, hidden money and assets, a decision made first, read only. E2e
`import-review.spec.ts`: an upload's serial conflict applied to its asset (run at PR time).
