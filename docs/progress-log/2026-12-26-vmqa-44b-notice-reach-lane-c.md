### 2026-12-26 — A workflow notice says who it skipped (VMQA-44 b, D-247, lane C)

VMQA-44 on the VM: a "Send a notification" step to the requester and "Group lead and department
head" reached only the requester, and the run said nothing. Part (a), the department head found
without a group, merged with #1080. This is part (b), under D-247 (Haider 12-25: record content
never goes to someone without access; skip, and say so in the run).

## What changed
- **The notify step** (`work_items/service/workflow_commands.py`) still only writes the outbox
  event; the engine decides and logs each person at send time (`no_access`). It now also works out
  the audience as the engine will (`notifications.notice_reach`: the same relatives and the same
  `access()` check) and returns it as the step's detail: `told`, `skipped` (user IDs) and
  `nobody_for` (the roles that resolved to nobody). Codes, counts and IDs only.
- **The engine** (`automation`): a command's result carries `detail`, and the interpreter keeps
  it on the log line its node leaves by (`CommandResult.detail` → `CommandDone.detail` →
  `Step.detail`).
- **The API** names the skipped people when a log is read (`skipped_names`, current names,
  `identity_access.user_names`); an ID no longer in the tenant is counted, never shown.
- **The record's Workflows tab** shows it under the step's result: "Not sent to Bilal Ahmed: no
  access to this record." and "Nobody to tell for: Group lead and department head." (en, ar, ur).
- **D-247.md** records the decision, including the two parts that come later: the editor warning
  (lane A) and the assigned-task notice exception (lane B's security review, after 30 Jan).

## Tests
- Interpreter unit: a command's detail stays on its step line.
- DB (`test_workflow_notices.py`): an incident with no group or department, a notice to the
  requester, "group_head", a technician and an outsider: told 2, skipped the outsider by name,
  nobody for group_head.
- Vitest (releases' Workflows tab): names joined, the role in words, a count when a name is gone,
  never an ID.
