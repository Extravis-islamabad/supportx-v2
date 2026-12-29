### 2026-12-29 — CI: filtered visual-matrix runs on N shards; findings in the step summary (lane C)

Runs 52363683085 (five areas) and 52379902362 (three) were cut off at the job's 90-minute limit,
a filtered run being forced onto one shard; and whether a run had overlaps or cut text in right
to left could only be judged by downloading the artifact. Plan approved by the coordinator
12-29 (~/Extravis/plans/lanec/ci-matrix-filtered-shards-plan.md). Own PR after 9 Jan; lane B
reviews CI.

## What changed
- **`shards` input** (1, 2, 3, 4 or 6; default 1) for a filtered dispatch; the nightly stays at
  six. One fixed-map expression replaces the four hard-coded counts. The spec's existing split
  (after the filter, balanced by shot count) does the rest. The input says each shard counts
  against the queued-runs gate and the org's concurrent jobs.
- **Findings in the step summary** (`deploy/scripts/visual-matrix-summary.py`, run in the merge
  job): screens with findings worst first (shots, with warnings, overlap, clipped, sideways
  scroll, axe), and each overlap and clipped element by screen, language, layout and widths,
  right to left first. Test IDs and tags only: the element text the spec records is dropped
  (public run pages); the spec no longer lets a `|` in that text pass as a separator. Capped at
  200 rows; nothing in the job log.
- **Artifacts unchanged** (the coordinator, 12-29): the matrix artifact uploads as today.

## Tests
- `tests/test_visual_matrix_summary.py`: counts and order, RTL first, the page's text never
  printed, a `|` in text never surfacing, the cap, the script's own exit codes. The CI policy
  tests (public artifacts and logs, triggers, required jobs) stay green.
- After merge: one dispatch with `screens=incident*` and `shards=2`.
