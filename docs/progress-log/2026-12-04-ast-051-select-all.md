### 2026-12-04 — REQ-AST-051 "select all N" for asset bulk jobs (Release 1)

**Done (no migration).** Asset bulk jobs can now cover every asset the list matches, not only
the rows ticked. With every row shown ticked and more matching, the selection bar offers all N
(the list's own `estimated_total`, so no new count endpoint). `POST /assets/bulk-jobs` with
`all_matching: true` takes the list's own query parameters (`filter`, `search`, `view`,
`product_type`, simple filters, `sort`) and resolves the IDs once, at the start, through the
list's builder (`views.listed`, now shared by `GET /assets`), so scope and ADR-053 rules apply as
on the list. The IDs are frozen on the job like picked IDs; the worker path is unchanged. Over
1,000 is a 422 `asset_bulk_too_many` with `{max, count}` and no job. The `asset.bulk_started`
audit entry now names the job and gains `action`, `all_matching` and `matched`.

**Why the list's total, not a count endpoint.** The list already asks for its total on the first
page, through the same statement, and refreshes live on the `assets` list channel; a second
endpoint would be a second query to keep in step.
