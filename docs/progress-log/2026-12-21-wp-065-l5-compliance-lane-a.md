### 2026-12-21 — WP-065 L5, licence compliance and downgrade rights (lane A)

**Built.**
- **Migration 0281:** `software_licence_rights` (the titles a licence may also cover). RLS is forced, the actor audit is on, and there is no DELETE grant. The downgrade is refused while a tenant holds a right.
- **Domain (pure):** the standing of a title (compliant, under-licensed, over-licensed; unlimited allowed counts as compliant), adding uses, and which licences a site may count (its own and the organisation's, never another site's: REQ-SAM-015 AC3).
- **Service:**
  - compliance computed live, one query a page of 50 (installed, own uses, downgrade seats given and received), with a status and site filter and a cursor;
  - imported installations count the same as manual ones (the coordinator, 12-21);
  - a downgrade use takes one seat of the giving licence's own cap (the coordinator, 12-21);
  - rights are set with If-Match and bump the licence's version; a right in use can't be removed;
  - allocation accepts a title the licence has a right to;
  - a licence holding seats can't be trashed: release them first (lane B's #1016 review).
- **API:** the overview, one title's compliance, and a licence's rights (read and replace). Audited; route permissions regenerated.
- **Console:** the Software page's Compliance tab (status and site filters; Installed, Allowed and Gap per title, so the licences list keeps no Installed column), the licence dialog's downgrade rights, and an "Under-licensed titles" tile on the licences tab (the first page's count, "+" when there are more). Labels in en/ar/ur.

**Tests.**
- Domain: the standing and site rules.
- DB (real Postgres, own throwaway): 8 green. 5 installed and 3 allowed is under-licensed by 2 with an imported installation (AC1); a site's own plus the organisation's licences (AC3); a downgrade right taking one own seat, and in use refusing removal; the overview filters and reads live (AC2); the right refused across tenants with a 404; a licence holding seats refused trash; the 0281 migration; the overview at 1,000 titles x 10,000 installations under its timing limit.
- The L4 installations and L2 licences suites green as regression (24).
- Vitest: 2 for the Compliance tab.

**Found and fixed while testing.** Reading another tenant's licence rights returned an empty list instead of a 404; it now resolves the licence first.

**Not in this slice.** #1019's cosmetic notes (a neutral label with no rows, ignoring a malformed `?order`) once it's on main; L6 expiry and renewal.

**Not pushed.** Committed locally and backed up to `backup/wp-065-l5`; the PR opens once #1016 (L4) is on main (the coordinator, Haider's 12-17 rule).
