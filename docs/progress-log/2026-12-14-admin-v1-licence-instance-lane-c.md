### 2026-12-14 — Admin V1: licence and instance settings on realtime `covers`; QA R4-22/23/24 (lane C)

The coordinator's admin V1 item for lane C (lane B converts the identity pages), with the QA 12-14 round 4(b) findings on the same two pages.

- **Realtime `covers` (§8.3):**
  - `LicencePage` and `InstanceSettingsPage` now name the query keys their channel covers (`queryKeys.entitlements`, `queryKeys.instance.settings`), so a refresh or catch-up refetches them. Both leave `channel-covers-pending.json`.
  - The licence page also reacts to `entitlements.changed`. Its own comment said a plan change sends it, but only `usage_changed` was handled, so a new plan didn't show until a reload.
- **R4-22:** the licence term's dates (from, until, maintenance) are UTC calendar days. They now show the day only ("1 Jan 2026"), never a local clock time ("1 Jan 2026, 05:00").
- **R4-23:** usage counts use the reader's digits and grouping ("7 of 50,000", not "50000").
- **R4-24:** the Country select says "Choose…" when empty. The "e-mail" half of R4-24 is withdrawn: "e-mail" is the house spelling across the labels.
- **Tests:** grouped counts and a day-only term date; a plan change shows live. The existing licence and instance suites pass (20), and so do the lint plugin's (48).
