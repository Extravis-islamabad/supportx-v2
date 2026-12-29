### 2026-12-29 — Vendor details S3: tax numbers, payment terms, address, bank details (item 34, VMQA-84; lane C)

Haider's S3 scope (12-28, through the coordinator), decision D-256. On the backup branch
`backup/vmqa-84-s3` (from S2); no PR until S1 and S2 are on main (no stacked PRs).

## What changed

- **Tax and payment:** NTN and sales-tax number (letters, digits, hyphens), payment terms in
  days (0 = on receipt, up to 365) and a note. On the vendor's page and form.
- **Structured address:** two lines, city, province or region, postcode and an ISO country
  code. The old free-text address is shown only while no structured address exists.
- **Bank details:** bank, account title and IBAN, behind one named policy check
  (`vendor_bank.may_handle_bank_details`). Without it the API leaves the fields out and refuses
  changes (403). The IBAN is checked (mod-97), sealed with the field cipher and shown by its last
  four; Reveal (recent sign-in, `no-store`) shows it once in a dialog and writes the audit entry
  `vendor.iban_revealed` without the IBAN. History records bank changes as redacted.
- **Which right:** open with Haider. Until he answers, vendors.manage AND
  purchase_orders.view_costs (the narrowest existing). His answer changes `BANK_RIGHTS` only.
- **Migration 9004 (placeholder, after 9002):** nullable columns on `vendors` with CHECKs (terms
  range, country code, sealed prefix, IBAN and mask together); no data step; the downgrade refuses
  while any tenant has any of them filled in.
- **Also fixed (S1's, folded into #1142):** the category-in-use refusal had a count but no plural
  forms, which the labels plural test refuses.

## Tests

- Domain: IBAN check, mask, normalising, tax-number shape, terms range (22).
- DB: details saved and in history; bank fields sealed, withheld without the right, refused
  (403) for a vendor manager without it, never in clear in row, history, outbox or logs; reveal
  audited without the value, 403 without the right, reauth_required on a stale sign-in, 404 for
  another tenant.
- Console: the page's sections, the mask and the reveal dialog, the form's body, no bank fields
  without the right.
- **Acronyms (Haider's 12-14 rule):** in Urdu, IBAN and NTN stay in Latin letters (NTN was
  "این ٹی این"), each with its full meaning in a tooltip, on the form (the field's tooltip) and on
  the vendor's page (the label, keyboard-focusable). New labels `vendor.field.ntn_meaning` and
  `vendor.field.bank_iban_meaning` in all three languages; Arabic keeps its spelled-out words.
- **Rights (Haider 12-29, D-256 point 5):** the mask with `purchase_orders.view_costs`; changes
  with that and `vendors.manage`; the reveal with that and the new `vendors.reveal_bank_details`
  (administrators by default, never vendor support; labels in three languages). The response's
  `bank_reveal_allowed` hides the Reveal button from a reader who sees only the mask. DB test:
  the money right alone sees the mask and gets 403 naming the reveal right, then reveals once
  granted it. Console test: the mask without the button.

## Left

- The e2e journey and the RTL check of the IBAN.
- Re-point after S2 at its queue turn (real migration number from the coordinator).
