### 2026-12-26 — Assets are priced in the base currency (D-253 PR 1, lane C)

Haider's D-253 (12-26, after VMQA-77): an asset's purchase currency is the tenant's base
currency, as a contract's is; totals never mix currencies. This is the core; the "Price needed"
view, the report counts and the upgrade check follow in PR 2.

## What changed
- **Assets** (`assets.currency_problems`): create, edit and import refuse a currency other than
  the base (`asset_currency_not_base`, naming the base), and a price sent to an asset whose
  currency is another. Only what is sent is checked, so an existing asset in another currency
  can still be edited (Haider fixes those rows).
- **Products** and the **disposal cost** follow the same rule.
- **Receiving** a purchase order in another currency makes the assets unpriced in the order's
  currency (the receipt keeps the amount); never refused, nothing converted.
- **Console**: the asset and product forms show the currency as the base code, read-only; an
  asset or product in another currency says "Bought in USD: enter the price in PKR" with a
  "Use PKR" button. Labels en/ar/ur.
- **docs/decisions/D-253.md** with Haider's six rulings.

## Tests
- DB: assets (refused on create and edit, legacy row editable, moved to base), products,
  receiving (unpriced in the order's currency, a later foreign price refused, the base one
  taken), disposals, financials: 56 passed.
- Vitest: assets 41 (the base shown read-only; the legacy note and "Use USD"), admin assets 6.
