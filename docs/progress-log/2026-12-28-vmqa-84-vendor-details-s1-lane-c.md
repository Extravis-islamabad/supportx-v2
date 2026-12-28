### 2026-12-28 — Vendor details S1: kind, manager, categories, contacts (item 34, VMQA-84; lane C)

BID-034 failed the VM QA on 26 Dec (one contact and an address only). Haider answered the four
questions on 12-27 (all as recommended); lane B agreed the model (its B8 scorecards build on it).
S1 is the data and the screens; S2 (documents with a type, expiry and reminders) follows.

## What changed
- **Kind:** `vendors.kind`, external (default) or internal. A tag on the list; lane B's
  scorecards leave internal vendors out by default.
- **Vendor manager:** `vendors.owner_id`, a person who may read vendors. They receive the
  scorecards and (S2) document reminders. Handed to the successor when that person's data is
  erased, as contract owners are (D4).
- **Categories:** built-ins (hardware, software, services, maintenance, telecom, consulting),
  made the first time a tenant's categories are read, and a tenant's own with en/ar/ur names and
  a colour. Several per vendor. Managed with vendors.manage (Q3) on Assets › Vendors ›
  Categories; a used one can only be retired.
- **Contacts:** several per vendor, one primary, on the vendor's page. The primary is mirrored
  onto the vendor's old contact columns (the form no longer types them) until a contract
  migration after 30 Jan. A support session gets e-mail and phone withheld, shown as "Hidden"
  (D-180). No contact's values are written to field history.
- **Erase contact (Q4):** blanks the personal fields in place after a confirm, asks for a recent
  sign-in, and is audited with IDs only. The contact then reads "Erased contact".
- **Migration 9001 (placeholder number):** the columns and three tables with forced RLS, and a
  once-per-tenant step copying each vendor's existing contact into a primary contact.
- **Live:** contact changes refetch the vendor page (`procurement.vendors_changed`, "contacts");
  category changes refetch every picker and the admin (`procurement.vendor_categories_changed`).

## Older contact history (Haider's option a, 12-28)
Vendor history from before item 34, when the contact person, e-mail and phone were edited on the
vendor itself, held those values. Erasing a contact now also blanks the old and new values of
that vendor's contact person, e-mail and phone history, through a migrator-owned function in
9001 bound to the erased contact (the app role cannot change history). The audit log records
only that the erasure happened: who, when, which record. Values still sent to the vendor's old
columns (API clients, the asset import) go to its primary contact, never to the history.

## Tests
- Domain: kind, manager, contact fields, the starting categories.
- DB: kind, manager and categories set, checked and filtered; a tenant's own category and what
  can't be removed; one primary, mirrored, promoted on removal, never in history; support masking;
  erase needs a recent sign-in, blanks, audits IDs only, and blanks the vendor's older contact
  history (never a live contact's, other fields or another vendor's); the old columns go to the
  primary contact; RLS on all three tables; the manager
  handed to the successor; the migration's copy step, its definer (app role only) and its downgrade guard.
- Vitest: the vendor page's details and contacts (Hidden, primary), erase after a confirm, the
  categories admin, the vendor form sending a changed kind only.
