### 2026-12-09 — Workflow changes audited (lane A, R1; REQ-RUL-026 AC3)

The RUL-026 gap check found five privileged workflow actions with no audit entry. The
coordinator ruled this a break of the §8 rule that every privileged action is audited, to fix
in its own small PR ahead of RUL-026 S1. The five actions:
- add a workflow;
- save its draft;
- publish;
- choose the templates that start it;
- switch it on or off.

**Built:**
- Five catalogue codes: `automation.workflow_created`, `_draft_saved`, `_published`,
  `_start_templates_changed` and `_enabled_changed`.
- Each entry names the workflow and its versions (record and published, plus on or off), never its definition or scripts (the coordinator).
- Create follows the business-rule pattern (an `AuditNote` set once the row exists), so a
  replayed create writes nothing.
- Labels in en/ar/ur.

**Post-R1 (REQ-RUL-026, the coordinator):** workflow and life-cycle draft history, a diff
between versions, and restore into the draft.

**Tests:** `tests/db/test_workflow_audit.py` runs all five through the API and checks one entry
each with the actor, plus none for a replayed create.
