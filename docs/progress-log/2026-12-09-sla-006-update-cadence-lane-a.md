### 2026-12-09 — REQ-SLA-006: the update cadence target (lane A)

**Scope:** WP-048a for Release 1. Migration 0241. The coordinator approved one PR with four
conditions, each covered by a DB test. Reviews: lane C (console), lane B (the migration).

**Built:**
- **The kind:** `TargetKind.UPDATE` (`update`, "Update cadence"), set per priority in the policy
  editor. Escalation levels can be set on it.
- **Windows as rounds:** a public update meets the open window and opens round + 1 on the same
  calendar. The met round is stored as it is, with its waiting levels cancelled, so each window's
  levels can run again. A late update still meets a missed window, which keeps its breach.
- **What counts (AC2, condition 4):** a staff member's public reply, a public note, or a note
  made public. Each stamps `work_items.last_public_update_at` in one versioned save, together with
  the first response when that is the case, and the SLA clock runs in the same save. The
  requester's own replies, private notes and automated notes (always private) never count. It
  uses the same "staff" rule as the first response.
- **Condition 1, pauses:** the window pauses when the policy pauses its resolution target (or
  names `update`), on the target's calendar. A window opened while the record is on hold starts
  paused.
- **Condition 2, ends:** resolve, close and cancel stop the window and never "meet" it. A reply on
  a finished record opens nothing. A reopen opens a fresh window, whatever the reopen rule.
- **Condition 3, the start:** the first window opens when the SLA applies (creation), through
  `clock.UPDATE_FIRST_WINDOW`. The spec does not say when the first window opens, so this is
  PENDING Haider, item 78: option (a) is built; (b), "at the first public response", is a
  one-line change. The PR is not queued before the answer.
- **AC3:** the record stamps `update_due_at`, `update_sla_state` and `update_breached` (any window
  ever missed). They are list fields, filters and report dimensions, so update breaches are
  counted apart from resolution breaches.
- **Console:**
  - the editor's target and level kinds;
  - the record's SLA panel shows the window with "restarts with each public reply or public note
    from staff", and no "change due date" (a window has no date set by hand);
  - history words;
  - labels in en/ar/ur.

**Migration 0241 (expand only):**
- widens the kind CHECK of `sla_policy_targets`, `sla_targets` and `sla_escalation_levels`;
- adds four `work_items` columns, and the update-state partial index CONCURRENTLY;
- down is refused while any tenant has an update target, window or level.

**Tests:**
- `tests/db/test_sla_update_cadence.py`: the first window at creation, and none for a P3; AC1 and
  AC3; AC2 with a reply, a public note and a private note, the levels per window, and the event;
  conditions 1 and 2.
- `tests/db/test_sla_update_cadence_migration.py`: up, down, and down refused.
- Vitest: the panel.
