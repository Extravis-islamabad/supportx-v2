### 2026-12-29 — One reader for import rows, failing closed (lane A, #1147 follow-up)

**Why.** Lane B's two non-blocking notes on #1147 (the held-row money mask): the rows list
(`rows_of`) and a decision's answer (`review_shown`) each read a row's payload their own way, so
they could drift; and both returned the stored payload when the run's target wasn't registered.

**Changed.** `system/service/imports.py`: one private reader, `_as_read`, gives each row's record
and payload as the reader may see them (the target's `visible` below scope `all`, then its
`review_for`), writing nothing back; `rows_of` and `row_shown` (was `review_shown`) both use it,
and a decision's answer takes both the record and the payload from it, so it matches the list
exactly (lane B's review nit). A run whose target
isn't registered shows no record and no payload, never the stored values.

**Tests.** DB: through a registered target the payload is masked; once the target is gone the
list and the single-row reader both show nothing; the table keeps the stored payload. Import
core 21, import API 3, asset import review 3.
