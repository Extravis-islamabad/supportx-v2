### 2026-12-23 — Polish round 3: console lists and record pages, the "More" tab menu, charts (lane C)

Round 3 of Haider's 12-17 UI tickets (the admin side).

## What changed

- **Lists:**
  - due soonest (overdue first) is the default incident order (A-06);
  - a wider subject and group (A-04, A-14);
  - "Pending" in the SR Approval column (A-15);
  - "Unassigned" for no technician (A-05);
  - the whole due chip, with no default-priority (i) in lists (A-16).
- **Record pages:**
  - the incident's Properties hold Group and Technician;
  - Site and Category are always shown ("Add" for an editor, "Not set" otherwise), and an Updated row is added (A-11);
  - the title is plain at rest (A-07);
  - a site name stays on one line (A-12);
  - "Approved. Take this request to start fulfilment." (A-13);
  - AI summaries have real bullets and capitals (A-09).
- **Tabs:** a "More" menu outside the tab list replaces the scroll arrows (A-10), with an e2e/axe check in light, dark, high contrast and Arabic.
- **Dashboards:**
  - "Unassigned" for an empty technician or group bucket (A-02);
  - crowded or long bar names run across, whole, and mirror in RTL (A-03).
- **Guard test:** the field-problem label guard skips membership tests, module constants and comments (lane A).
- **R-16:** closed as covered by R-01.
- **Labels:** new keys in en/ar/ur.
