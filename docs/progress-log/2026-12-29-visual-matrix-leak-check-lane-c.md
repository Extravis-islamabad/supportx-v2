### 2026-12-29 — The nightly visual matrix says where its time goes, and an SPA soak (lane C)

The 29 Dec nightly was cancelled: shard 2 reached its 90-minute limit. Every shard slowed over its
run (shard 2 went from 7.9 s to 22.1 s a shot, first 60 shots against the last 60). Each shot is a
full `page.goto`, a fresh document, so the matrix could not show an app memory leak. A restart
alone could hide one, and a support agent keeps one tab open all day (the coordinator).

## What changed
- **Samples every 25 shots** (`frontend/e2e/tests/leakMetrics.ts`), kept in each shard's index as
  `metrics`:
  - the browser: the latest page's JS heap, DOM nodes, listeners and documents, and the pages
    open in the whole browser;
  - the server: the API's own answer time for `/api/v1/ready` and one list;
  - the runner's memory and the host's free memory.
  The merge step writes a first → last table per shard into the run summary. It warns when the
  API's answer time grew more than threefold, since a server that slows matters on the demo stack
  too.
- **Context restart:** every 150 shots, each shard closes its browser context and signs in
  again. Layout and language stay with the person, and the theme is set again. The samples before
  and after a restart show what it gave back. `VISUAL_RESTART_EVERY=0` turns it off.
- **SPA soak** (`spa-soak.spec.ts`, a seventh job, full nightly only):
  - one console tab, signed in, 8 rounds of about 25 in-app route changes with no reload:
    incidents, a record, requests, dashboards (ECharts), assets, CMDB with its map, reports and
    back home;
  - after each round, a forced GC, then the heap, DOM nodes, listeners and the API's times;
  - each change is checked against the page's own address: a change the router did not follow
    is a failure, and a soak where most changes failed turns the job red, so it can't silently
    measure nothing (lane B's review);
  - `soak.json` (routes by name, never record IDs; at most 50 failure lines) plus two small SVG
    curves in the artifact;
  - `leak_suspected` when the heap after GC ends 10 MB and 15 % above round 2 and rose in each of
    the last three rounds. That's a finding to ticket as QA-BID-010, never a red job.

## Tests
- The merge script was run on made-up shard and soak files (notes, warnings, summary table).
- tsc, ESLint and Prettier on the e2e package. The specs run only in the Visual matrix workflow,
  so the first real check is that workflow's run.
