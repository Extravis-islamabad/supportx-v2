### 2026-12-23 — Polish round 2b: My requests as a table, message cards (lane C)

Round 2b of Haider's 12-17 UI tickets.

## What changed

- **R-07:** on a wide screen, both "My requests" tabs are a table:
  - request;
  - status;
  - expected by (always, D-241; late said in words);
  - assigned to (a name only, masked per D-180/181);
  - last updated.

  A phone keeps the cards. Priority is held for Haider's answer. The portal list rows gain
  `technician` and `late`, from the R-08 panel's rules in one lookup per page
  (`portal_panel.standing_of`).
- **R-11:** portal conversation entries are message cards (initials, name and time; the
  requester's own tinted), one shared `MessageCard` for issues, service requests and changes.
- Labels in en/ar/ur: `portal.list.request` and `portal.list.updated`.
- R-16 moves to round 3.
