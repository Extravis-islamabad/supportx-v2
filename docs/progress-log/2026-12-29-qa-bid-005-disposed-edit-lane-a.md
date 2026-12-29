### 2026-12-29 — QA-BID-005: editing a disposed asset, its approver and its money (lane A)

**Why.** VM QA, bid item 13 (coordinator, 29 Dec): editing a disposed asset always failed with an
unnamed "This field is required." The server asks a reason for any change to a disposed asset
(REQ-AST-017 AC3), but the console's Edit form had none. People without `assets.edit_disposed`
still saw Edit and Change state on a record the dispose dialog calls read-only.

**Changed.**
- Asset page: on a disposed asset, Edit shows only with `assets.edit_disposed`, and its form says
  the asset is disposed, with a required "Reason for the change" field. The reason goes with the
  PATCH and is kept in the history; a refusal of it shows under the field, not as an unnamed line.
  Change state shows only where the life cycle lists an allowed move out (the seeded one has
  none). A technician working through a ticket gets no location change on a disposed asset.
- Disposal: "Approved by" offers active people only (`UserPicker activeOnly`, the users list's
  `status = active` filter), as the server refuses a deactivated approver (`approver_not_active`).
- Money on the asset pages (record, list, disposal, financials, consumables, and the incident and
  request costs that read through `useMoney`) shows the currency's code, never a symbol
  ("USD 25", D-251), through purchasing's `formatMoney`.

**Tests.** Console: without the right, no Edit and no Change state on a disposed asset; with it,
Save without a reason is refused on the field with no request, and with one the PATCH carries it.
Money assertions moved from "$" to the code (financials, stock, incident parts).
