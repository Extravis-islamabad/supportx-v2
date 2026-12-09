### 2026-12-09 — R1 changes bundle: CHG-116 time per stage, PROGRESS clean-up (lane A)

**Scope:** PR 2 of the R1 bundle. The coordinator split it from the problems PR (#850). No
migration. One review: lane C (analytics).

**Built:**
- **REQ-CHG-116 "time per stage":** for each change stage, `time_in_<stage>_seconds` is the
  stage's first visit.
  - It runs from the first move into the stage to the first move out of it. A change is raised
    in submission, so submission starts at creation.
  - It reads only the stage field's rows in `field_changes`, and only their timestamps
    (coordinator): never another field's values.
  - It is null until the change leaves the stage.
  - The change report source keeps its per-viewer visibility.
  - Eight measures, `average_time_in_<stage>`, labelled "time in … (first visit)", so a rework
    loop is not read as a longer stage.
  - Two built-in tables, by change type over 90 days, as a report holds at most four measures:
    "time in stages up to implementation" and "time in stages after implementation".
- **PROGRESS:**
  - the WP-060 S1/S7 lines moved out of WP-061b into WP-060, marked merged (lane B's section,
    told on the PR);
  - WP-045d's stale "#396" note replaced;
  - the post-R1 list added with REQ IDs.

**Post-R1 (the coordinator, 2026-12-09), listed under WP-045d:**
- "changes that caused incidents" (REQ-CHG-116 = REQ-CHG-083 AC3): REQ-CHG-083's flow plus a
  `supportx_report` grant on `work_item_links`;
- "incidents linked per problem" (REQ-PRB-073): the same grant;
- REQ-CHG-082 AC3, the saved CAB summary (a table), plus services in one step and sites (cmdb);
- REQ-CHG-116 approval time per level (WP-061a/WP-063) and budget versus cost (WP-054).

**Tests:** `tests/db/test_change_reports.py` gains
`test_req_chg_116_time_in_each_stage_is_its_first_visit`:
- submission 2 h, planning 4 h with a later rework visit not added, CAB review 1 h;
- implementation never reached, so no data;
- both built-in reports run;
- another tenant's report never counts the change.
