### 2026-12-21 — WP-065 L6, licence expiry reminders and renewal (lane A)

**Built.**
- **Shared rule (#1023, separate PR):** `app/shared/reminders.py`, the lead-time rule contract renewals already used: the shortest lead time reached is sent, longer ones passed over, nothing after the end. Procurement keeps its D-230 default and delegates (lane B, rule 8).
- **Migration 0282:** `software_licence_reminders`, one row per lead time and expiry date, unique; RLS forced; the app may only add rows. The downgrade is refused while a tenant has a reminder.
- **Reminders:** an hourly sweep in each tenant (paused when read-only) records the lead time reached (60, 30, 7 days, the spec's Appendix A) and announces `assets.software_licence.expiry_due` through the outbox. A rerun or a second runner sends nothing twice.
- **Notifications:** a record source through the one engine: the licence's owner hears it; a licence with no owner reaches the people who may manage software (the coordinator, 12-21; a contract always has an owner, so lane B's side never meets this). Checked at send time (`software.view`); never the cost or a key. The link opens the licence in its tab.
- **Renewal (AC2):** `POST /software/licences/{id}/renew` (If-Match, `software.manage`, audited `software.licence_renewed`): one renewal period on, or a chosen later date. The field history keeps the previous date; reminders start afresh for the new one; L5's compliance reads the date live, so a lapsed licence counts again at once.
- **Console:** "Ending within 30/60/90 days" on the licences list; the licence dialog's renewal section (next renewal and type, the reminders recorded, Renew). Labels in en/ar/ur; the variables are `software_licence.*`, apart from the SupportX licence's own `licence.*`.

**Tests.**
- Domain: 5 (lead times, a late licence, renewal periods and month ends, renewal only later); shared rule: 6 (#1023).
- DB (real Postgres, own throwaway): 5 green. Reminders once each and never a flood; owner, and managers with no owner; access and no cost; renewal by period and by date, the history, a stale version, reminders afresh; a lapsed licence counts again in compliance once renewed; RLS. The 0282 migration test (forced RLS, SELECT and INSERT only, refused while held) green; as regression, L5's compliance and the licences suites and lane B's contract renewals (6) green.
- Vitest: 2 (the renewal section and its request; the "Ending within" filter); the software suite (14) green.

**Not in this slice.** Raising a renewal request from a licence (REQ-SAM-019's "can create"), not in R1 unless asked.
