### 2026-12-21 — R-01..R-03: the portal on the console's shell; A-08's showcase dates (lane C)

Haider's 12-17 UI tickets. The rule is "one design for all roles": the portal uses the console's
shell, with the requester's menu only. The portal keeps its own routes and guard; only the frame
is shared.

- **R-01:** the portal renders `AppShell` (side bar, rail or top band per the person's own
  `nav_layout`, which they can change from the header as in the console; a drawer on phones).
  - The requester's menu keeps its show-when rules (approvals, tasks and surveys only when they
    apply), in the order G2 asked for on phones, now in every layout: Home, Catalogue, My
    requests, Approvals.
  - Two additions to the shared shell in `packages/ui`, with no console change:
    - nav items take an optional `count` (a plain chip, never antd's Badge: the budget);
    - `AppShell.linkTo` makes items real links (QA 12-13 P-01).
  - The portal's own top menu, `PhoneNav` and its 1100 px column are gone.
- **R-02:**
  - `NotificationBell` moves to `packages/ui` with an `onOpen(link)` prop. The server already
    stores a requester's portal path in their entries (REQ-PRT-024), so no link mapping is
    needed.
  - The header search and Ctrl+K / ⌘K open the portal's own `/search`, never the console
    palette.
- **R-03:**
  - The portal uses the console's density (compact) and type scale.
  - `usePersonalAppearance` moves to `packages/ui`, so a requester's saved text size, theme,
    digits, Urdu script and dates apply in the portal too.
- **A-08:**
  - `tooling/showcase_seed.py` moves 27 more per-record tables with their record. Leaving
    ai_summaries out is what made a summary read "2 weeks ago" on an incident "made today".
  - `_NOT_MOVED` names every table left out, with why: future-facing, logs, derived.
  - `tests/db/test_showcase_backdate_tables.py` checks both lists cover every per-record table
    with a time, against the real schema.
  - Running freshen on a tenant waits for Haider (the new showcase, D-242).
- **Tests:**
  - portal: the requester-only menu, the approvals count, the phone drawer, the bell opening a
    portal page, search by button and Ctrl+K, the text size (mutation-checked);
  - console: notifications unchanged.
