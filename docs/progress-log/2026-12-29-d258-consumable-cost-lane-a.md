### 2026-12-29 — A consumable's unit cost behind the money right (D-258, lane A)

**Why.** Lane A's BID-028 code check: on main a consumable's unit cost, and every stock ledger
line's, was shown to anyone with `assets.view`, while asset money sat behind
`assets.view_financials` (D-157). Haider decided (D-258) it is money too.

**Changed.**
- Reads: the consumable's record and list and every ledger line leave `unit_cost` out for a
  reader without `assets.view_financials` (absent, never null or 0), the answer to their own
  writes too; `_CostWithheld` as a licence's cost is withheld.
- Writes: adding or changing a consumable with a cost, or receiving stock with one, needs the
  right; without it the request is refused (403), never silently dropped. The consumable import
  goes through the same services, so a cost column is refused the same way. A purchase order's
  receipt keeps its order line's cost (purchasing's own money rights).
- Screens: the cost field (new consumable, receive) and the record's cost line show only to
  those who may see money.
- `docs/decisions/D-258.md`.

**Tests.** DB: a stock keeper without the right sees no cost on the record, list or ledger, and
is refused setting one while the same writes without a cost go through; the admin sees it.
Stock API 11, goods receiving 10, PO receiving 14. Vitest: no cost shown or asked for without
the right.
