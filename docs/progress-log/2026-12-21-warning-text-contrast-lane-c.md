### 2026-12-21 — Warning text that reads, and "402 bytes" (lane C)

Two findings from the coordinator's QA of #1014 and #1017, fixed once in the shared UI.

- **QA-1221-6 (Medium, accessibility, before the demo):** warning-coloured TEXT used Ant
  Design's #faad14, 1.9:1 on white (WCAG AA needs 4.5:1). That covers R-08's "Taking longer than
  expected" line and 11 console texts (`Typography.Text type="warning"`). Fixed in the theme's
  `colorWarningText`, which Typography's warning type already uses, so every use picks it up with
  no page change:
  - light: #9a5a00, 5.47:1 on white and 5.02:1 on the page grey;
  - high contrast: #874d00 (6.79:1);
  - dark: unchanged (it already read).
  Icons, tags and borders keep `colorWarning`: they are not text. `theme-contrast.test.ts` now
  checks `colorWarningText` on every surface in every mode; it failed at 1.9:1 before the fix.
- **QA-1221-4:** file sizes under 1 kB read "402 byte", and in Urdu the English word "byte".
  `formatSize` spells bytes out (Intl's long display): "402 bytes", "1 byte", Urdu "بائٹس".
  The test covers en, ar and ur.
