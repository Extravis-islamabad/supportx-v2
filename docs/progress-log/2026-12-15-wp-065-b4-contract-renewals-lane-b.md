### 2026-12-15 — WP-065 B4: contract screens, renewal reminders and renewals (lane B)

Migration 0261. REQ-CON-006..008, D-230, mock 11.

- **Screens.** The WP-054 S1b contract screens, kept local until now, land here: the list, the record, the form, contract types, a vendor's page, and a Contracts tab on asset and CI pages. The tab shows only with contracts.view; a link to `?tab=contracts` without it falls back to the details. The form sends a cost only for holders of contracts.view_costs (D-164), so anyone else can save without a 403.
- **Reminders (REQ-CON-006).**
  - Default lead times are 90, 60, 30 and 7 days, editable per contract: whole days, positive, distinct, at most 10.
  - They go to the owner and up to 10 named people who can read contracts, through the notification engine (`contract.renewal_due`).
  - `contract_reminders` holds one row per period and lead time, so a reminder is never sent twice.
  - Of the lead times reached at once, only the shortest is sent; the rest are recorded as passed over.
  - A renewed contract gets no more reminders.
- **Renewal (REQ-CON-007).**
  - A new contract record for the next period (`renewed_from_id`), with the type, vendor, owner, sites, terms, reminder settings and covered items. The old one becomes renewed.
  - A renewals tab lists every period; the cost shows only with the right.
- **Auto-renewal (REQ-CON-008).** At the end, a new period of N months, recorded by the system. Switched off before the end, the contract expires instead.
- **Tests.** DB tests (reminder rules, once-only and no flood, renew with items, auto-renew and off, recipients and access), Vitest (the renew tag, reminder chips, renew with If-Match).
- **Cut.** The renewal request from a template, telling free e-mail addresses, documents and line items (B6), a top-level Contracts menu entry.
