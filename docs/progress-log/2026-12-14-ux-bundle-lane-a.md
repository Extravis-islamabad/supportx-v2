### 2026-12-14 — UX bundle: R5-UX, C-02 and C-10 re-checks (lane A)

Lane C's UI/UX pass at 1470 (en), 390, Arabic and 125% (qa-full-2026-12-12.md, "UI/UX pass
(R5-UX)"), and its re-checks of #930. The coordinator's rulings are noted where they apply.

## Done

- **R5-UX-11, incident Board cards.** A card now carries the priority tag, the SLA tag and the
  technician with an avatar, using the same components as the list. A card shows a field only
  when the server lists it for that reader (ADR-047), the same rule as the Cards layout.
  "Move to" is an icon at the card's end, with the same accessible name. `StageBoard` gains an
  opt-in `moveAs="icon"`; the release board keeps its link (lane C told).
- **R5-UX-9, the incident ID on unread rows.** The unread dot's place is kept on read rows too,
  and the ID column is 116 px wide, so "INC-88" shows whole and IDs line up.
- **R5-UX-18, last column cut mid-word (every list).** Ant Design draws the edge a wide table
  scrolls under in `colorSplit` (about 6% black, unseen). The theme now sets it to 25% of the
  text colour for tables, in every mode, so a cut column reads as "scrolls on". This is one
  change for SR, Changes, Releases, Assets and Incidents. The table's scrollbar track takes the
  same colour. A contrast test covers every mode (the same palette serves Arabic).
- **R5-UX-12, "4 Overdue" vs "55 Overdue".** The scope is now named on both: the personal
  counters read "Assigned to me, overdue" and "Assigned to me, due today", and Home's tile reads
  "All overdue" (en/ar/ur).
- **R5-UX-1, KPI tiles.** A tile no longer repeats the card's title above its number. "Data as
  of" is said once for the dashboard, beside its filters; a widget behind the rest by more than
  two minutes still shows its own time (REQ-RPT-008 AC1). "Now" shows only beside a filter the
  count ignores (D-119), where it explains something.
- **R5-UX-2, chart dead space.** A chart takes the height its card really has (measured), not
  the planned row height, so it fills the card.
- **R5-UX-38, 39, 40 (390 px and Arabic).** On a phone the notice strip keeps a 16 px gutter.
  The incident counters stack two a row on a phone instead of a sideways row. A mirrored date
  axis swaps its edge-label alignment, so the first and last dates stay inside the card in
  Arabic.
- **C-02 re-check (notices).** The band shrinks as soon as the pointer leaves the strip (no blank
  band after a notice goes). The band takes the leading notice's colour, so "N more" and the ✕
  sit inside it.
- **C-10 / R4-17 re-check (assets at 1470).** The defaults are exactly REQ-AST-047's nine
  columns, with the serial number moved to the chooser. The tag stays pinned at the start. State
  is pinned at the end only while the whole table fits its pane, because a pinned end column
  always covers the column scrolled under it (the coordinator's ruling: spec defaults, nothing
  under the pin at rest).
- **Portal.** A request opened from Approvals is titled "Approvals" in the browser tab, like
  the menu.

## Tests

- New: `assets/pinning.test.ts`, a pane-width case in `assets/batch.test.tsx`, board cards
  (hidden and visible fields) in `incidents/list/layouts.test.tsx`, `charts/src/rtl.test.ts`,
  the scroll-edge contrast in `ui/src/theme-contrast.test.ts`, the band shrinking on pointer
  leave in `ui/src/layout/layout.test.tsx`, and the tab title in `portal/src/approvals.test.tsx`.
- Changed to the new behaviour: `dashboards/qa-wp036.test.tsx` (as-of once; "Now" beside an
  ignored filter) and `problems/problemCounters.test.tsx` (the counter's new name).

## Still open (lane A, from the same pass)

R5-UX-3 to 8 and 10 (dashboards and lists), 16 and 17 (record tabs), 19 and 20 (list
toolbars, changes list), 23 (the SR header hides a breached first response), 26 to 29
(portal), and 34 to 36 (admin). R5-UX-13 (inline-editable panel values) needs a plan first;
lane B blocks on field access.
