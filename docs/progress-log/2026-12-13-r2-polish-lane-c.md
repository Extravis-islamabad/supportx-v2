### 2026-12-13 — R2 polish: tasks, worklogs, the SLA line and the stage rail (lane C)

Small fixes from lane C's round 2 QA (2026-12-13), on lane A's work_items screens (rule 8, lane A reviews):

- **R2-3, a request's done tasks:** struck through and muted, with "Done by <name> · <when>" from the task's own `done_by` and `done_at` (D-154d). The incident tasks' `usePeople` moved into its own module so both lists use it.
- **R2-4, the worklog form:**
  - Log time sits beside Start timer in one row;
  - the form closes once the entry is logged;
  - the totals are a compact bordered grid.
- **R2-5, the worklog start picker:** offers "Now". It's our own: it sets the current instant, the same in every zone. Ant Design's stays hidden because it reads the browser's clock (D-035). This adds `DateTimeField now` and one label, `datetime.now`, in en, ar and ur.
- **R2-8, long stage rails** (more than 6 stages): every stage name takes two lines' height, so the dates stay on one row when "Acceptance testing" wraps. The wrapping itself is unchanged (D-155).
- **R2-9, the SLA policy line:** a spaced dot between the name and the version; the flex cell had dropped the spaces.

**Not done, with the reasons:**
- **R2-2** (a status chip in the change and release headers) contradicts D-155 A1: a staged record's status lives in the panel only, never twice.
- **R2-6** (the toast over a notice banner): toasts start below the header by design (UI pass 2, agreed with lane B). Clearing a banner needs its live height; proposed for after Monday.
