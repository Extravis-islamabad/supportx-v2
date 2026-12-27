### 2026-12-14 — Inline-editable panel values, P3: service requests and the change owner (R5-UX-13, lane A)

Builds on #942 (P1 and P2: the cue, the shared `InlineField`, and incident assignment in place).
Frontend only: the service request PATCH already exists and applies ADR-047 (lane B confirmed
`WorkItemOut` carries `read_only_fields`, `hidden_fields` and `masked_fields` for every type).

- **API client:** `useUpdateServiceRequest` is the request's PATCH with If-Match. It never
  confirms a loss of access by itself, and it refetches on a conflict.
- **Site** edits in place. It is offered only when `operations.edit` is allowed and the field is
  not read only, hidden or masked; the tenant's required "why" is asked for when `edit` says so.
- **Technician** edits in place among the group's members, through the request's assign action
  (D-154, history and notices as from the dialog). A hand-over out of reach opens the assign
  dialog preset, and the inline editor closes quietly (`HandedOff`).
- **Group** opens the assign dialog preset: a group move needs a reason (D-053).

- **Change owner (R5-UX-22):** the one live select among display-only values is now an
  `InlineField` like the rest, saved through the change's assign action with If-Match. It is
  offered only when `operations.assign` is allowed.

Tests: `requests/srInline.test.tsx` (the site goes through the PATCH with If-Match; a read-only
site has no editor), and a case in `changes/approvals.test.tsx` (the owner reads as a value at
rest and saves through assign with If-Match).

Left for later, as lane B listed (no server change needed): the change's own fields (type,
reason, risk) come from the change details and save through it, with stage locks via
`read_only_fields`; a standard change's 409 `standard_change_locked` goes to its existing
confirm (`HandedOff`), never confirmed by itself; and priority goes through `change_priority`.
Release panels are lane C's, which adopts `InlineField`.
