### 2026-11-30 — D-189 and D-192: charge the approved estimate; material edits go back (lane A)

**Why:** checking D-189 against #633 found that an edit after approval could change the charge
without re-approval. Haider's D-192 closes that gap.

- **Migration 0212:**
  - `work_items.approved_estimate` and its period, backfilled per tenant for approved requests
    not yet charged;
  - `work_item_approvals.kept_from_id`, a composite key within the tenant.
- **D-189:** the approved estimate is fixed at approval, at submission without one, and on
  re-approval. The charge uses it. It shows like the estimate does. History names the change,
  never the amount.
- **D-192:**
  - material means a marked or priced answer, the quantity, or the requested-for person;
  - a restart opens at stage 1 when the price moves, otherwise at the first stage that reads
    the change;
  - earlier stages are kept as a system action;
  - open tasks are cancelled and re-planned with new IDs;
  - once fulfilment started, a material edit gets a 409.
- **Tests:** DB, 8 new tests, plus the restart, price, approvals, fulfilment and migration
  files, all green. Unit tests 1271.
