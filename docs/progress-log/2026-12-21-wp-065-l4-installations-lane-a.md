### 2026-12-21 — WP-065 L4, installations and licence allocation (lane A)

**Built.**
- **Migration 0255:** `software_installations` and `software_allocations`. RLS is forced, the actor audit is on, and there is no DELETE grant. The downgrade is refused while a tenant holds an installation.
  - One live installation per asset, title and title version.
  - One live allocation per licence and installation, and per licence and person.
  - An allocation has exactly one target.
- **Domain (pure):**
  - the cap from `allowed_uses` (unlimited: none);
  - the tracked-by match (computers or people);
  - auto-allocate's order: the site's licence, then the department's, then the organisation's; the one ending soonest first; only licences in force.
- **Service:**
  - an installation is never refused for want of a seat (the coordinator, Haider 12-21): without one it stays unallocated, and L5 counts it as over-deployed;
  - allocation locks the licence row before counting, so a race for the last seat has one winner;
  - uninstalling releases the installation's allocations in the same transaction;
  - history and outbox events throughout.
- **API:** list, add, uninstall, a licence's allocations, allocate, release, and auto-allocate. Audited, with Idempotency-Key and If-Match.
- **Console:**
  - the Software page's Installations tab (a title's installations with their licence or "Unlicensed", add, uninstall, auto-allocate);
  - "Allocated n of m" in the licence dialog;
  - the asset's Software tab;
  - labels in en/ar/ur.

**Tests.**
- Domain: 8.
- DB: 7. An installation without a seat is kept; the cap; the last-seat race; site-first auto-allocate; uninstall frees; view/manage rights; RLS on both tables.
- The 0255 migration test.
- Vitest: 2 for the Installations tab; the software and asset suites (48) green.

**Not in this slice.** The licences list's Installed column and compliance (L5); downgrade rights (REQ-SAM-014, L5); imported installations (I4).
