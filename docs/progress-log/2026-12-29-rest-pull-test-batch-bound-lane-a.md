### 2026-12-29 — Two REST-pull tests no longer depend on the machine's speed (lane A)

**Why.** `test_a_role_taken_away_mid_run_stops_the_next_batch` and
`test_a_run_killed_after_page_one_reads_again_and_makes_nothing_twice` act at a batch boundary
and count what the core's first batch made (100 rows). The asset target also stops a batch after
`BATCH_SECONDS` (2 s) and leaves the rest to the next batch, so under load part of the first 100
slipped past the boundary: 2, 15 or 72 instead of 100, on main too (load ~22, 29 Dec).

**Changed.** A `whole_batches` fixture lifts the asset target's time bound for these two tests
only; the time bound isn't what they test. No product code changed.

**Tests.** `tests/db/test_discovery_rest_pull.py` 12/12 at load ~16.
