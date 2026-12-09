### 2026-12-09 — REQ-ASG-015: explain and test an assignment (lane A)

**Scope:** WP-048a for Release 1. No migration. The coordinator approved it with two conditions:
person IDs and counts only, shown to automation admins only; and real saves unchanged. Review:
lane C.

**Built (the SLA-032 pattern: one code path, nothing written by a test):**
- **Traces:**
  - `automation.domain.assignment.route(..., trace=)` records each routing rule as matched,
    no_match, site_mismatch or kept_group;
  - `choose(..., trace=)` records each group member as picked, away, at_cap, not_this_turn or
    higher_load, with load and open count;
  - a call without a trace returns the same choice (unit-tested).
- **Decide and commit split:**
  - `route_record` is now `decide_route` (reads only) plus its run-log row;
  - `auto_assign` keeps its lock and writes (the round-robin turn, the waiting event, the run
    row), and its gates and candidate reads are the shared `_skipped` and `_candidates`;
  - `preview` (`automation.preview_assignment`) uses the same gates, members and `choose` with
    no lock and no writes.
- **AC1, explain:**
  - the auto-assign history ref now also keeps `candidates` (user ID, outcome, load, open count)
    and `load_cap`; the assignment run row keeps them too, also when nobody was picked;
  - the history API returns them, with the people named, only to holders of `automation.manage`
    or the type's area right; anyone else gets the method alone;
  - the console's why-line adds "Who was considered: <name> (<reason>), …".
- **AC2, test:** `POST /{type}/assignment/test` with sample values (rule inputs, priority,
  group, `custom.*`; unknown names refused), for automation admins only.
  - It runs business rules (read only), the rule-person step, routing and assignment the way a
    save does.
  - It returns the group, the technician, the rules checked and each member with why.
  - A business rule's refusal answers as the save would (422 `rule_refused`).
  - Admin › Automation › Routing has "Test an assignment".
- Labels in en/ar/ur: candidate and rule outcomes, the assignment reasons that had none
  (`nobody_available`, `all_at_cap`, `no_members`), the skip reasons and the error.

**Tests:**
- `tests/db/test_assignment_explain.py`:
  - round-robin parity over three saves (test then create picks the same person, and the test
    writes no run row, turn or event);
  - load balancing with an away member;
  - the history explains to admins only, with IDs and counts and no names stored;
  - the test endpoint refuses non-admins and unknown fields.
- Domain unit tests for both traces.
- Vitests: the drawer and the why-line.

**Post-R1 (the coordinator, 2026-12-09), REQ-ASG-015:** "missing skill" and "excluded" (there is
no skills model or exclusion concept). People outside the eligible pool are not listed; the
explanation says it lists the group members who may work the record. The PROGRESS lines follow
once #852 (the same WP-048a section) merges.
