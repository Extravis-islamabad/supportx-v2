### 2026-12-13 — Shared UI minors from the QA 12-12 round (lane C)

Four small shared-UI fixes from lane C's ITSM QA (2026-12-12):

- **RTL tab arrows:** the earlier and later arrows now point away from the tabs, to where the hidden ones are. Ant Design's icons don't mirror themselves, so in Arabic both had pointed inward.
- **The Appearance popover:**
  - in the menu, each label sits above its control, so "Compact side bar" and "شريط جانبي مضغوط" fit;
  - it opens inward from the menu in RTL too (it ran off the left edge).
- **Arabic and Urdu dates:** the day and time join with the Arabic comma "، ", not a Latin one.
- **The search shortcut** reads "⌘ K" on Apple devices (the handler already took Command) and stays left to right in RTL. One new label, `palette.shortcut_mac`, in en, ar and ur.

Tests: the date joiner and the platform check; the ui suite passes. The arrows, the popover and the shortcut were checked live in LTR and RTL.
