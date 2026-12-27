### 2026-12-16 — D-234: purchase order number format as a tenant setting (lane B)

Migration 0270. Haider's D-234 via the coordinator: PO-142 stays the default; a bank may choose
PO-2026-0142.

- **Setting** (`procurement_settings`, one row per tenant, created on first save):
  - prefix (2-6 capital letters);
  - the year (the year the order is raised, in the tenant's time zone);
  - padding (0-8 digits; the longest number fits `display_id`'s 20);
  - "restart each year", allowed only with the year: refused on save, and by a database check
    too.
- **Turning the year off while restart is on is refused** (`po_restart_needs_year` on the year),
  never silently switched off.
- **Counters:**
  - default: one continuous counter, the `PO` row orders always used, so a new prefix or the
    year shown continues the numbering;
  - restarting: one counter per year (`PO_2027`). The counters' key rule now takes digits
    after the first letter (0270 widens 0011's check).
- **Switching mid-year:**
  - on: this year's counter starts after the continuous one, so no second 0001;
  - off: the continuous counter goes past this year's last.
  - Both happen in the save's transaction under the counters' locks, never backwards. An order
    being created holds the settings row FOR SHARE, so its format and counter are on one side of
    a switch.
- **Existing numbers never change.**
- **API:** `GET`/`PATCH /procurement/settings` (If-Match; version 0 before the first save), with
  the next number as a preview (never reserved).
  - New right `purchase_orders.configure`: admins; vendor support never holds it.
  - Audit `procurement.settings_changed`, field history, the outbox event
    `procurement.settings.changed`, and the tenant broadcast to refresh the page live.
- **Console:** Purchasing › Purchase order numbers: the form, an example ("PO-2026-0142") as
  you type, the saved next number, and "existing orders keep their numbers". Labels in en, ar
  and ur.
- **Tests:**
  - domain (16);
  - DB: the default, a bank format with old numbers kept, no repeat across a year boundary in
    either mode, the mid-year switch both ways, refusals, If-Match, rights and RLS;
  - the migration: up/down/up, the yearly key only after 0270, the downgrade refused once
    numbering is saved;
  - Vitest: the example rule, save with If-Match, no access without the right.
- **Next:** the showcase gets PO-YYYY-NNNN in the seed PR (with the demo roles and contracts).
