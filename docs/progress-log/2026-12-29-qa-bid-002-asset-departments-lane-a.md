### 2026-12-29 — QA-BID-002: the asset list's department names without the department list (lane A)

**Why.** Bid QA on the Mac stack (coordinator, 29 Dec): a storekeeper (Faisal Butt, bank tenant)
opening Assets after receiving a purchase order saw two 403s on `GET /organization/departments`.
Seeing assets doesn't include `departments.view`, but the list read the department list to name
its Department column.

**Changed.**
- The asset list page (`AssetListPage`) brings a `departments` map, ID → name, for its rows,
  as it already does for holders, parents and products (organization's `department_names`,
  read in the tenant's session).
- The console's asset list asks for the department list only when the person holds
  `departments.view` (the live list keeps renames instant for them); otherwise it shows the
  page's names.
- `DepartmentName` (the asset, consumable, loan, booking and request screens) no longer asks
  for the list without `departments.view` and no longer reports a refusal. Without the right the
  name stays empty, as before but without the error. Naming departments there for those people
  is a follow-up.

**Tests.** DB: a department-held asset listed by a technician comes with its department's name
(test_asset_holders_api.py). Console: a storekeeper sees the page's name and no department
request is made; someone with `departments.view` sees the live list's (renamed) name.
