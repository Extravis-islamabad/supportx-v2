### 2026-12-22 — Northwind's purchase order approval limits (lane C)

`make bank-seed` now gives Northwind Islamic Bank (D-242) PKR approval limits, so demo step 2
(amount-routed approval, WP-065 B2) routes the order instead of approving it at once. The bands
were agreed with lane B (B2's owner) and the coordinator on 12-22:

| PKR total (with tax) | Stages |
|---|---|
| 0 to under 500,000 | Head of IT (approver@): any |
| 500,000 and above | Head of IT, then the finance controller (finance@): any each |

- Named people, never roles, so no other holder of a role becomes an approver. The buyer and the
  storekeeper are in no band.
- Idempotent: a band already there with the same bounds is skipped, so a run that stopped
  half-way adds the rest (lane B). A tenant with a PKR band of other bounds gets none added (one
  could overlap). Nothing is ever changed or removed (rule 5h). Only the bank's own step runs
  it, never another tenant's.
- A new bank role, "Purchase approver" (purchase_orders.view + view_costs), for the Head of IT.
  Lane B: deciding needs no right, but the inbox card opens the order, which does.
- Demo-script constraint (lane B, D-223): the demo order's requester must be neither approver,
  and neither may edit its draft. The script has the buyer as requester and submitter.

Tests: `tests/test_showcase_bank.py` covers the bands (from 0, no gap or overlap, open top,
approver and finance only), the POST bodies and keys, a half-way run completed, a tenant's own PKR bands kept, and the
approver's role. `tests/db/test_showcase_bank_seed.py` checks the 2 bands, and that a second run
adds none (4/4 on a throwaway database).
