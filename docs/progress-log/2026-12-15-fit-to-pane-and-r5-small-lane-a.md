### 2026-12-15 — Lists fit their pane, RTL fade, phone notice band, record-tab fixes (lane A)

The coordinator's R5-UX-18 fix after #940 (lane C's re-check: the fade read as "more", but
Changes still cut Status on a 4-row list and Releases cut the release manager), plus #940's two
misses from lane C's ar and 390 batch, and two small record-tab items. Frontend only.

- **Lists fit their pane (R5-UX-18).** `useColumnWidths` takes an optional `fit` built on a pure
  `fitColumns`: each column has a minimum that holds its common values (status, priority, a
  person's name) plus a share of the room left over, and the table scrolls only when the
  minimums cannot fit (a phone). A width someone dragged is kept. Cells too long for their width
  end in "…" with the whole value on hover; a cell that already titles itself (`CellText`) adds
  no second title. The pane is measured by a shared `usePaneWidth`.
  - **Changes:** fits 1470 whole, with Status at 210 px ("Awaiting acceptance").
  - **Service requests:** fits 1470 whole, with Status and Due ("Due in 2 d") kept whole; the
    subject and the item share the room.
  - **Releases** (lane C's settings): stage and status at 170, the manager and engineer as people
    columns, the type gives way first, the subject grows. Twelve columns do not fit 1470, so the
    later ones scroll behind the fade.
- **The fade in right to left (lane C, 12-15).** Ant Design marks the hidden side physically
  (`ping-left`/`ping-right`), while its edge layers are logical. The CSS is now generated from one
  rule (`tableFade.ts`): the layer on that side in this direction, the gradient from that edge
  inwards. A unit test covers all four combinations.
- **R5-UX-38 (the 390 notice band).** The gutter is `padding-inline` on the band itself (it never
  matched the bordered notice), and the band takes the colour of a notice that is itself the
  alert, so the ✕ sits on it.
- **R5-UX-17.** With no tasks, only "No tasks yet" shows (the live region stays for the first
  task).
- **R5-UX-16.** "Someone is typing" sits in the conversation's filter row, so the first message
  is right under the filters and nothing moves when someone types.

Tests: `fitColumns.test.ts`, `tableFade.test.ts`, the band colour in `layout.test.tsx`, the
no-tasks case in `parts.test.tsx`, and the SR resize case updated (a fitted pane starts at the
minimum). Changes 52, SR 44, Releases 52, ui layout and table 71+, parts 15, conversation 12.
