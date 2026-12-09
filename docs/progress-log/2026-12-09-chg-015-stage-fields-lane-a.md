### 2026-12-09 — REQ-CHG-015: a change's custom fields per stage (lane A)

**Scope:** PR B of the CHG-016/CHG-015 plan. The coordinator approved option (a), about one
session: no generic template designer (that is on the post-R1 list). No migration. Review: lane
C (console).

**Already on main:**
- change templates are seeded per change type for every tenant;
- `stage_rules` accept `custom.<key>` and plan sections;
- `required_to_leave_stage` on leaving a stage and `read_only_in_stage` on PATCH.

**Built:**
- **AC1, required in planning:** checked when the plan is sent for approval. A move into a stage
  approval's raising status (`planning_awaiting_approval`, and likewise for the other stage
  approvals) also checks the current stage's "required to leave" fields. The approval's outcome
  leaves the stage by itself, decided by an approver who cannot fill them. The move dialog
  already asks for missing `custom.*` values.
- **AC2, read-only after CAB review:**
  - a new rule flag, `read_only_from`: read-only in that stage and every later one, in the order
    of the type's stages (JSONB, no migration);
  - the record view's `read_only_fields` now includes the template's stage read-only fields, so
    the console disables them;
  - the PATCH refusal (`read_only_in_stage`) is unchanged, so the server refuses regardless.
- **Console:**
  - **Admin › Change fields** (`/admin/change-fields`, `config.service_desk` or
    `settings.manage`):
    - "Custom fields", the generic custom-fields tab for entity `change`;
    - "Field rules by stage": pick a change template and a stage, then tick shown, required to
      leave, read-only in this stage, or read-only from this stage on, for each custom field and
      plan section. Only the stage rules are saved, with If-Match, and rules for other fields are
      kept.
  - **The change page's Details tab:** custom fields in the section of the first stage the
    template names them in (else "More details"). Fields the current stage hides are left out
    unless they hold a value, read-only fields are locked, and the others are edited with
    If-Match.
- Labels in en/ar/ur.

**Tests:**
- `tests/db/test_change_stage_fields.py`: AC1 (sending the plan for approval is refused while the
  field is empty and passes once it is filled); AC2 (from implementation on, listed in
  `read_only_fields` and the PATCH refused with `read_only_in_stage`, at "scheduled" and at "in
  progress").
- Unit test for `read_only_in` with `read_only_from`.
- Vitests: the grid saves `read_only_from` with If-Match and keeps the other rules; the change
  page groups, hides and locks fields.

**Post-R1 (the coordinator, 2026-12-09):** a generic template designer for changes (option (b)).
