### 2026-12-09 — R1 problems bundle: PRB-074, PRB-073 AC2, PRB-007 (lane A)

**Scope:** the coordinator split the R1 bundle in two. This is PR 1 (problems); PR 2 covers the
changes items and the PROGRESS clean-up. No migration. One review: lane C.

**Built:**
- **REQ-PRB-074 AC1:** ProblemsPage shows the personal counters every type has (REQ-INC-128):
  overdue (a missed target date), due today, waiting on me, updated by others, and unassigned in
  my groups.
  - They are live on the problems list channel, and refresh every minute for the clock-based ones.
  - Each counter opens the view of the same code, and the view selector names it.
  - `PersonalCounters` now takes its counters and test-ID prefix as props; incidents are
    unchanged.
- **REQ-PRB-074 AC2:** a built-in "problems" dashboard:
  - four key numbers: open, open known errors, time to root cause, time to resolve;
  - eight report widgets;
  - built in like the others, so every tenant has it with no set-up; hidden from anyone who may
    not see problems.
  - A widget ID longer than 40 characters drops its `report_` prefix.
- **REQ-PRB-073 AC2:** the problem impact answer gains `around_fix`, the caused incidents reported
  in each of the four seven-day windows either side of `resolved_at`.
  - It is counted over the same per-reader visible incidents as the other figures.
  - It is empty until the problem is resolved.
  - The analysis tab draws it with a "before: n; after: m" line.
  - Also new: an "accepted known errors by age" report.
- **REQ-PRB-007:** problems get cmdb's impact view at `GET /problems/{id}/ci-impact`, a path of its
  own because `/impact` is already the incident figures.
  - It shows the business services on the problem's CIs (AC1) and hidden items as unnamed
    placeholders (AC3).
  - New for problems and changes alike, **AC2:** `records`, the open incidents and changes on the
    CIs in view that the reader can see, by display ID. Each type is read through its own
    `staff_rows`. Closed records and the record itself are never listed; the cap is 100, with
    `records_more`.
  - The console mounts the same panel on the problem's CI tab.

**Deferred (post-R1, listed in PROGRESS by PR 2):** REQ-PRB-073 "incidents linked per problem" as
a report field. The reporting role has no SELECT on `work_item_links` (only the app role, 0039),
so it needs a grant migration.

**Tests:**
- `tests/db/test_r1_problems_bundle.py`:
  - counters;
  - the dashboard listed, its widgets run, and hidden without problems rights;
  - `around_fix` windows from a fixed resolution, and visibility-limited;
  - problem impact: services, open records (no closed one), a reader without incidents rights
    sees the change only, tenant B 404;
  - a change's records never list itself.
- Vitest:
  - problem counters live (AC1) and opening their view;
  - the problem impact panel: services, a hidden item, records linking to their pages;
  - the before/after summary.
