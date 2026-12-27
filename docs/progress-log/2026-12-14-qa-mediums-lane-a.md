### 2026-12-14 — QA 12-13 medium items and lane C's round 4 (lane A)

Frontend only, no API or migration change.

- **Sticky top bar (C-17):** the top bar stays in view on every page. Everything else that sticks
  to the top sits below it through one constant, `HEADER_HEIGHT`: the record side panel, the
  new-incident side column, the reports matrix header row, the admin menu and the branding
  preview (lane C's review of the approach).
- **Notice strip (C-02):** it never shrinks under the pointer while notices show (a live notice
  getting shorter), only when the last one goes or the person folds the others away. The notice,
  "N more" and the dismiss sit in one band.
- **Assets list (C-10, R4-17):** "Parent asset" is wider and every column ends in an ellipsis
  with its whole value as the tooltip, never cut under the pinned State column.
- **Portal nav (P-01):** real links (open in a new tab, read as links).
- **Portal request form (P-09):** Cancel asks before throwing typed answers away.
- **Approvals (R4-2, R4-3):** a request opened from Approvals stays there (the nav marks
  Approvals, the back link returns to it) and offers Approve and Reject on the page. The decision
  dialog, now one component, names the request.
- **Item details (R4-4, R4-11, R4-12):** a question already ending in "?", "؟" or ":" gets no
  second colon; typed answers are bidi-isolated ("Notepad++" in Arabic); the portal's question
  inputs match the subject's size.
- **Realtime covers:** lane A's files are done (PROGRESS ticked); the 10 admin and identity files
  left went to lanes B and C (the coordinator, 2026-12-14).

**Tests:** shell (sticky bar), layout (the strip's floor), portal approvals (R4-2/3/4/12) and
catalogue form (P-09); asset tests follow the wider column and the cells' titles. Portal 124,
ui layout/shell/catalog 85, console assets, requests, reports, admin and incidents (302) pass.
