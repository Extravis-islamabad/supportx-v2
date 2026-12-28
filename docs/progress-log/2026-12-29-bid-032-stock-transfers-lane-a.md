### 2026-12-29 — Consumable stock moves between sites (BID-032, lane A)

**Why.** Lane B's bid QA script found that stock could be received, issued, adjusted and taken
back, but never moved from one site to another, which BID-032 names. Plan approved by the
coordinator on 2026-12-29. Built on a branch; ready and queued after 8 Jan. **Migration 9032 is a
placeholder**, booked at its turn.

**Changed.**
- **Migration 9032 (placeholder):** the movement kind CHECK gains `transfer`; the sign CHECK lets
  a transfer row go either way and ties it to a `transfer_id` (no other kind has one); the column
  and an index to read a transfer's two rows. 0130's text comes back on the way down, which
  refuses while a tenant has a transfer. At the re-point both CHECKs are compared with the live
  parent database.
- **Service `transfer()`:** out at the source row, in at the destination site, in one
  transaction, as two ledger rows sharing a transfer_id, with an event each and the minimum
  checked at both sites. Never more than `available_at()` says (on hand, or the lot's: nothing
  reserves consumable stock, the coordinator 2026-12-29; a reservation would subtract there),
  never to the same site, and only for someone who manages stock at both sites. Both stock rows
  are locked in id order, so two opposite moves wait instead of deadlocking. A batch-tracked lot
  moves with its number and dates (made at the destination the first time).
- **API:** `POST /assets/consumables/{id}/transfers` (Idempotency-Key, audited as
  `asset_consumable.transferred`), answering both rows; the ledger shows `transfer_id`.
- **Screen:** "Move to another site" on the consumable page: from which site's stock, to which
  site, how many, which lot, why. The ledger shows a move's out and in signed.
- Labels in en, ar and ur.

**Tests.** DB: a move in one pair of rows (balances, events, audit); never more than available,
never the same site; a site-scoped person can't move to a site they don't manage (and no stray
row stays); a lot moves with its number and expiry; two racing moves never take the same units;
the minimum at both sites; RLS; the migration (CHECKs up and down, the guard). Vitest: the Move
dialog asks where the stock goes before it can be sent.
