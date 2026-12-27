### 2026-12-16 — Lane B bundle: #970/#968 QA polish and the showcase's purchasing demo (lane B)

No migration.

- **Contract cost with its currency** (the coordinator's #970 QA, the R5-UX-42 class): the field
  reads "Cost (PKR)", in the contract's currency, or the tenant's for a new contract.
- **Cancel beside Save** in the contract and purchase order drawers, matching the console's other
  drawers. The shared drawer footer's padding is lane C's, in their next bundle (all 72 drawers).
- **No access, for someone who manages roles** (the #968 QA: an admin met "ask your
  administrator" on Purchasing): NoAccess now says "Access is managed in Admin › Roles" to
  holders of roles.manage, and "Ask your administrator" to everyone else. The wording is lane C's
  suggestion: no nudge to self-grant. Labels in en, ar and ur.
- **The showcase's purchasing demo** (for 8 Jan; `tooling/showcase_procurement.py`, called by the
  seed, idempotent):
  - roles "Purchasing – buyer" on Omar Farooq and "Purchasing – finance" on Nadia Iqbal
    (`PURCHASING_PEOPLE`, the one place to swap a persona; neither the admin nor the approver,
    so separation of duties shows);
  - vendors Dell Technologies and Microsoft;
  - three active contracts: Dell ProSupport renewing in 20 days (the reminder shows), Microsoft
    365 auto-renewing for 12 months, and Dell server maintenance.
  - The run prints the made records with their IDs for dibpl-seed-ids.txt.
- **Tests:**
  - Vitest: cost in USD on a new contract, Cancel, and the roles-manager wording;
  - static: the personas keep separation of duties, every right named exists, the buyer has no
    prices, and the contracts cover the demo;
  - DB: the full showcase seed run.
