### 2026-12-29 — The built-in buyer role (D-254 point 6, lane B)

**Why.** D-254: a buyer sees purchase prices, never asset or contract money. Point 6 makes that
the default of a built-in role, after the 8 Jan demo. The plan was approved by the coordinator on
29 Dec.

**Changed.**
- identity_access: `buyer` joins the built-in roles, with the base rights (own profile, people
  and sites to pick from).
- procurement: the buyer holds purchase_orders view, view_costs, create, edit and cancel, plus
  vendors.view and contracts.view, through each permission's defaults.
- It never holds receiving (the storekeeper's, D-254 3), invoice matching, order deletion, asset
  money or contract costs. Approving isn't a right: approvers are named in the order limits, and
  the raiser is refused there (ADR-060 §5).
- No migration: built-in roles' rights are computed in code, and a tenant gets the role row on
  its next roles read (as 0121 did). A tenant's own roles have `custom_` keys, so they can't clash.
- Labels: "Buyer" with its description and scope, in en/ar/ur. The role matrix and the
  route-permission map are regenerated.

**Tests.**
- Unit: the role matrix, and a guard that names the rights the buyer must never hold.
- DB: a buyer raises, edits and cancels a priced order, can't delete it, and reads a contract
  without its cost.
- DB: the built-in role sits next to a tenant's own "Purchasing – buyer", which is left unchanged.

**For the product owner, still open.** Whether a buyer may enter invoices (it holds
purchase_orders.edit, which invoice entry needs; accepting stays with match_invoices). Whether
vendor bank details follow view_costs (lane C's item 34, D-256).
