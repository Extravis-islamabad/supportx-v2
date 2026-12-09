### 2026-12-09 — REQ-CHG-016: planned and actual times per stage (lane A)

**Scope:** PR A of the CHG-016/CHG-015 plan (`~/Extravis/plans/chg-015-016-plan.md`, approved by
the coordinator). No migration. Review: lane C (console).

**Already on main, checked by this PR's tests:**
- each stage's entered and left times (stage entries, on the rail);
- a schedule row for every stage on the path;
- the completing status stamps the actual end;
- the time spent per stage for reports comes with #851.

**Built:**
- **AC1:** a change's implementation now starts when the work starts. An approved change lands in
  "implementation scheduled" (the window is booked) with no actual start. Leaving that status
  ("implementation in progress") stamps it, and the first start is kept. If the stage is left
  without that status, it starts as it ends. The rule is `changes.WAITING_TO_START`, for changes
  only; releases still start on entering a stage (REQ-REL-026).
- **AC2:**
  - the change's schedule table has "Correct times" once a stage has started, for whoever may
    edit the change;
  - actual start and end, with a required reason; only the changed fields are sent, with the
    row's own If-Match;
  - history keeps `schedule.<stage>.actual_*` with the reason;
  - the audit log records `change.actual_time_corrected` (stage, fields, reason).
- Labels in en/ar/ur.

**Tests:**
- `tests/db/test_change_stage_times.py`: AC1 (none when scheduled, the start at in progress, the
  end at implemented with the start kept); AC2 (422 without a reason, 409 on a stale If-Match,
  history with the reason, the audit row).
- Vitest in `schedule.test.tsx`: the dialog sends only what changed, with If-Match, and only after
  a reason is given; it is not offered without the right to edit.
