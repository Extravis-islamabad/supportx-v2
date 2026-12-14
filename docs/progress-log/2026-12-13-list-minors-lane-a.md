### 2026-12-13 — List minors from QA 12-12 (lane A)

**Built** (frontend only, no API or migration change; low risk for the POC release):
- Changes, releases and service requests: the last column no longer runs past the table. Each
  table's scroll width is now the sum of its own column widths (a person's dragged widths
  included) plus the selection column, as the incident list already did (QA 12-12 #11).
- Incidents: the unread dot sits on the same line as the cell content, so unread rows are no
  taller than the others (QA 12-12 #12).
- Service requests list: priority, technician and due (SLA) columns, as on incidents.
- Releases list: priority as a coloured tag, as on the other lists.
- Problems list: the ID is bold in the text colour, as on every other list (QA 12-12 #10).

**Left out:** the "IT /" breadcrumb (the ESM desk, by design); the double `/read` (dev
StrictMode only); the `/cancellation-request` 404 (needs an API change); the empty problem
cards and the History-tab scroll (not low risk); the closure code (#914 shows it).

**Checks:** console tsc; eslint and prettier on the five pages; vitest on the four list test files
(60 passed).
