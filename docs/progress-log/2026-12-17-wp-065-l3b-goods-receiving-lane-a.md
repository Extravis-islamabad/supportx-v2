### 2026-12-17 — WP-065 L3b, assets and stock received from a purchase order line (lane A)

**Built.**
- **Migration 0277:** receipt keys on assets (receipt, line and unit, unique per tenant) and on consumable movements (receipt and line). Expand only; the downgrade is refused while any tenant holds a record a receipt made.
- **Receivers:** assets registers two receivers in procurement's registry (lane B's B3-1, #1008), since procurement can't import assets. Both run inside receiving's own transaction.
  - **Asset lines:** one asset per unit, in the default in-stock state with its tag. Each carries the line's product, unit cost and currency, the order, the vendor, the cost centre and the receipt's site.
    - Serials go to the first units in order.
    - A serial another asset holds refuses the line (`serials` / `asset_serial_taken`).
    - A product that isn't an asset kind is refused (`receipt_not_asset_product`).
  - **Consumable lines:** the stock rises at the receipt's site through consumables' own receive. The movement's receipt keys are set on the INSERT, because the ledger is append-only for the application role.
- **Rules:**
  - The same receipt line again returns what it made.
  - Records are made whatever the receiver's asset rights; receiving is procurement's job, rights-checked there, as for received licences (L3).
  - A free-text line (no catalogue product) makes nothing, and receiving reports it "counted".
- **Refactor:** `create_asset` and `consumables.receive` were split into their rights check and a core, with no behaviour change; every asset suite passed.
- **From #1008's review (the coordinator's ruling: they land here; lane B's patch):** an empty receiver result reports the line "counted", and the receiving tests save and restore the receiver registries instead of clearing them.

**Tests.**
- DB: 8 receiver tests:
  - one asset per unit with serials in order;
  - a repeat returns the same assets, and two lines of one receipt each make their own;
  - a taken serial refuses the line, with nothing kept;
  - the wrong product kind is refused;
  - assets are made without asset rights;
  - stock rises once at the site;
  - a missing or lot-tracked consumable is refused;
  - a free-text line makes nothing.
- The 0277 migration: up, down, up, and refused.
- Lane B's receiving suite with these receivers registered, plus their counted test; models-match.

**Not in this slice.**
- Lot-tracked consumable receiving (needs a lot number on the receipt; LATER).
- A deep link to one licence (`/software?tab=licences&licence=<id>`), for lane B's receive dialog.
