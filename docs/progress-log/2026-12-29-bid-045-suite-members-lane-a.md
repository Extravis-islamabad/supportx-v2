### 2026-12-29 — A suite's member titles on screen (BID-045, lane A)

**Why.** The bid QA code check found a suite's member titles could be set only through the API
(`PUT /software/titles/{id}/members`), and nothing read them back.

**Changed.**
- `GET /software/titles/{id}/members` (software.view): a suite's live member titles by name; a
  title that isn't a suite has none.
- Titles tab: each suite gets "Members", a dialog with its members by name; with
  `software.manage` they are replaced as a whole (If-Match on the suite), never another suite
  offered. Live with the catalogue (`software` query keys).
- Labels en/ar/ur.

**Tests.** DB: members read back by name, none for a plain title, a trashed member drops out,
another tenant gets 404. Vitest: the Members button only on suites, names not IDs, the save with
If-Match and the member IDs.
