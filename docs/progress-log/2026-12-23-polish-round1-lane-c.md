### 2026-12-23 — Polish round 1: portal home, the catalogue form, the setup banner (lane C)

Round 1 of Haider's 12-17 UI tickets (plans/qa-coordinator/ui-tickets-2026-12-17.md), in the
order the coordinator set on 12-23. R-06 (the home's brand banner) waits for Haider's answer on
#1048 (the hero search button, same area).

## What changed

- **A-01** (console): the "What should technicians see?" banner asks on Home and Admin only,
  never on every page. "Hide this question" closes it, remembered per tenant and person in this
  browser. Admin › Roles still answers it, and "their groups" applies until then (D-073).
- **R-04** (portal home): the summary uses the console's KPI cards, and each card that opens a
  list is a real link. A new card counts what is due in the next 7 days. Its backend is
  `due_soon` on GET /portal/summary: open incidents and service requests in the "My requests"
  tabs' reach, with the due date the requester is shown (`resolution_due_at`, D-241) in
  `[now, now + 7 days)`. Late ones are left out. It is an additive field.
- **R-05** (portal home): one even grid (1, 2 or 3 across) for the start cards and the items,
  all at one card size.
- **R-13** (catalogue item): the form is wider, with a panel beside it (below it on a phone):
  - the price exactly as the item's card shows it (only when the tenant shows prices, D-184;
    nothing else about cost);
  - what is included, who approves, delivery, and what happens next.
- **R-14** (catalogue item): beside the disabled "Send the request", the notice names each
  missing question, and each name focuses its field.
- Labels in en/ar/ur:
  - `access_settings.close`
  - `portal.home.due_soon`
  - `portal.catalog.still_needed`
  - `portal.catalog.next_title`
  - `portal.catalog.next_text`

## Tests

- DB: `test_r04_due_soon_counts_my_open_requests_due_in_the_next_seven_days`:
  - inside the 7 days counted;
  - late, later and closed left out;
  - another requester never counts the first one's records;
  - another tenant unchanged.
- Vitest:
  - console `people.test.tsx` (A-01);
  - portal `home.test.tsx` (the due-soon card);
  - portal `catalog.test.tsx` (the R-13 panel, R-14's named fields and focus).
