### 2026-12-05 — REQ-AST-052 loans and bookings move on merge (Release 1)

**Done (no migration).** Merging a duplicate asset no longer refuses when the duplicate is on an
open loan or booked ahead. Its open loan and live bookings (booked, not yet ended) move to the
asset kept, in the merge's transaction: the loan item and each booking point at the survivor, the
survivor goes in use and is held by the borrower (or the department lent to), as a new loan does,
so the borrower's "my assets" shows it with the same due date. The duplicate's holder is
cleared through the same holder path a return uses (its holding ends, with history), but without
the automatic move to stock: the trashed duplicate keeps its state, and restoring it never brings
back a second "held" copy for the borrower. Its pending acknowledgements are withdrawn as a
closed audit withdraws them (soft delete, version + 1, the acknowledgement's changed event);
answered ones stay as history, and the survivor's new holding asks on its own when its type does.
A survivor held by someone other than the moving loan's borrower is never taken from them: the
merge is refused before writing (409 `asset_merge_survivor_held`, also shown in the preview).
Held by the same borrower, only the loan moves. Both assets' holder lines carry the other
asset's tag as their reason, so each history names the merge. Each moved row gets a history line
(`asset_merged`) and an outbox event, `assets.loan.moved` or `assets.booking.moved`, which the
existing loan and booking realtime handlers publish (tenant, asset and the borrower's channel).
The `asset.merged` audit entry gains `loans_moved` and `bookings_moved`.

**Refusals (409, nothing changed).** `asset_merge_both_on_loan` when the survivor is lent too;
`asset_merge_booking_clash` when a moving loan or booking shares a moment with one of the
survivor's bookings (its dates named); `asset_merge_loan_clash` when a moving booking falls in the
survivor's open loan (LN and due date named); `asset_merge_survivor_held` (below). The preview returns the same answer up front
(`moving`, `refusal`), and the console's merge dialog says what will move or what is in the way.

**Why new event types.** Adding `moved` to the `change` Literal of `assets.loan.changed` or
`assets.booking.changed` changes a published schema (tooling/event_schemas.py calls it breaking);
two new types are additive and reach the same screens.

**Why past bookings stay.** Returned loans and lapsed, cancelled or handed-over bookings stay on
the merged asset as its history, like the merged asset's own history lines (the asset merge keeps
history on the merged record, reachable through its alias). A handed-over booking names a loan
whose returned item names the merged asset; moving one without the other would make them disagree.

**Open:** licence allocations (licences not built).
