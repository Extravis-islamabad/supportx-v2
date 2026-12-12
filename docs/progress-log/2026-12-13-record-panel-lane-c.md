### 2026-12-13 — The record panel's field patterns on incidents, requests and changes (lane C)

Haider's QA 12-12 ask: the right-hand panel on incident, service request and change records read as plain black text. The coordinator approved lane C's proposal: one pattern per kind of field, shared by all three types.

- **A first card, "Status and service level", on all three:**
  - the status tag;
  - priority, on requests (on incidents it stays editable under Properties);
  - a decided approval as a tag with its icon;
  - first response and resolution as countdown badges: blue while running, amber past the warning point, red once overdue, grey while paused, green when met on time and red when met late;
  - the closure code once closed.
- **The other field patterns:**
  - people get an avatar and their name, with the address on hover; nobody reads as a dashed avatar;
  - sites, departments, groups, categories, catalogue items, paths, change types and reasons, and channels each show their icon;
  - impact and urgency show as level meters;
  - change risk is a tag, and low now reads green;
  - the request panel gains its Group row.
- **Unchanged:** inline editing (EditableValue, with its keyboard "Edit <field>" button); the panel sections lane A owns (SLA detail, assets, CIs, reminders, followers).
- **New shared code:**
  - in `packages/ui`: `PersonValue`, `ChipValue` and `LevelMeter`;
  - in `pages/incidents`: `StatusSlaCard`, `SlaBadge` and `ApprovalTag`.
- **Accessibility:**
  - colour is never the only signal: each tag carries words and an icon, and avatars, icons and bars are aria-hidden;
  - tones come from the readable TAG_TONES palette;
  - the countdown is a timer that isn't announced, and a change of state is said politely.
- **Labels:** one new key, `incidents.panel.status`, in en, ar and ur.
- **Tests:**
  - vitest for each renderer and the SLA tones (34 new);
  - the existing incident, request and change suites (393 tests) and the ui and labels suites pass;
  - a new Playwright spec, `record-panel.spec.ts`, checks the RTL mirroring, axe in English and Arabic, and measured Arabic contrast. It runs in CI only, never against the shared stack.
- **Gaps:**
  - the change schedule (planned start and end) lives behind the Schedule tab's own endpoint, not on the record, so it isn't in the panel;
  - the chips don't filter the list yet: the lists' URL filters differ by type.
  - Both are listed for after Monday.
