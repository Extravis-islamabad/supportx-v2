### 2026-12-10 — The QA 12-09 Majors as Playwright regressions (lane C)

The full QA (Haider's 12 steps, 409 rows, 105 bugs: 0 Blocker, 25 Major) found 25 Majors. Each is now a Playwright test in `frontend/e2e/tests/qa-majors-*.spec.ts` (9 files, one per module), named `QA <bug id>: …`, so a fixed major can't silently come back.

- **Live, 13 (fixed on main):** P1-01, P1-03, P1-06, P1-07, P1-18, P1-20, P2-01, P2-03, P2-05, P2-07, P3-02, P6-01, P6-03. P1-06 mocks the erasure API in the browser and cancels, so no erasure ever reaches a server.
- **Parked, 12:** each is `test.fixme` with its bug ID, written against the fixed behaviour; the fixing lane deletes that line. #874 covers the P4s, #876 the P5s, #887 P1-19. P1-08 (the zone name), P7-03 and P8-08 have no fix yet.
- **@smoke on the POC journeys** P3-02, P4-07, P5-01, P5-05, P5-08 and P7-03. Only P3-02 runs today; the rest are parked.
- **Checks:** never run against the shared stack (the e2e setup writes its DB and Keycloak); CI's Stack smoke is their first run. e2e tsc, ESLint and Prettier are clean.
