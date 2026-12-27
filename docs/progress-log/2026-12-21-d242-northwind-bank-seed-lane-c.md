### 2026-12-21 — D-242: Northwind Islamic Bank, the 8 Jan demo's tenant (lane C)

A second demo tenant beside the showcase, which stays the QA tenant. The seed's tenant-specific
data now sits in a `Profile` (`SHOWCASE`, `BANK`); a profile picks which steps run, never their
order. The showcase's run is unchanged: its idempotency keys are pinned by a test and its DB
tests pass as before.

- **Northwind's data** (`tooling/showcase_bank.py`): PKR and Karachi time; four sites (head
  office, the central IT store, two branches); three cost centres; a Dell Latitude laptop (PKR
  385,000) and Microsoft Office Professional Plus (PKR 62,000 a seat); the Storekeeper role
  (view and receive only, never an approver), Asset manager and Contract manager, with the
  buyer's and finance's roles; the Dell support contract (renewing ~40 days after the seed, so
  its reminder shows on 8 Jan) and a Microsoft agreement; PO numbering PO + year + 4 digits.
- **Never made:** a purchase order or a receipt (PO-2027-0001 and RCV-1 are the demo's); any
  unread notification.
- **People:** seven invented personas, each with their job on their profile.
- **Quick sign-in on `bank.localhost`** (dev only, lane B's five conditions): a fixed host →
  tenant allow-list; each host offers and signs in only its own tenant's personas; the same
  loopback gate; the bank's own password and TOTP key (`make dev-quick-sign-in` makes them in
  the dev .env only if empty, never printed), and without them the bank is not offered; the
  chart and production refuse the new settings.
- **`make bank-seed`**, like `make showcase-seed`.
- Tests: `tests/test_showcase_bank.py` (invented names, no test text, own IDs, no order or
  receipt, storekeeper rights, PKR amounts), `tests/db/test_showcase_bank_seed.py` (a full run:
  demo-ready, no order or receipt, no unread, a second run adds nothing),
  `tests/test_quick_sign_in_hosts.py` and the extended quick-sign-in and chart tests.
- Open: the Arabic and Urdu spellings of the personas' names and titles go to Haider (24 Dec).
