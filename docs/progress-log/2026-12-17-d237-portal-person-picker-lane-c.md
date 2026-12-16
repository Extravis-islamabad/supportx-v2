### 2026-12-17 — D-237: the portal person picker, names only, in a tenant scope (lane C)

D-237 point 8: person questions on portal request forms get a picker. Whom requesters can find is
a tenant setting, "my site" by default. Built to lane B's spec for identity_access (lane B
reviews and blocks on exposure).

- **Migration 0273:** `work_item_portal_settings.people_search_scope` (site, department,
  everyone; default site). Expand only. The downgrade refuses per tenant while a tenant chose
  another scope (rule 5h, as 0261 does).
- **identity_access:**
  - `name_only_match`, split out of person_search's masked branch, matches display, first and
    last name plus the folded display name;
  - LIKE metacharacters are escaped;
  - word similarity matches from three characters, so Arabic and Urdu spellings and typos
    match;
  - a name holding an address never matches.
  - `search_people_names` and `may_name` share one predicate:
    - live, active people;
    - never service or vendor-support accounts;
    - the viewer's own site or department;
    - no site finds nobody.
  - Results: at least 2 characters, at most 20, no total.
- **Portal:**
  - `GET /portal/people` has its own rate bucket;
  - the scope comes from the setting, never from the request;
  - the form's person field shows "Chosen person", never an ID, for a restored answer.
- **The re-check at create is keyed on the person, not the client header** (the header is the
  caller's to set):
  - anyone without `users.view` is held to the scope on every path;
  - out of scope gets the same `user_not_found` as unknown.
- **Behaviour change (lane B):** a requester's on-behalf picker no longer matches e-mail
  addresses (`people_matching(viewer=...)` searches names only without `users.view`); staff keep
  e-mail search.
- **Console:** the setting on Admin › Portal › People. Guide: `docs/guides/portal-person-questions.md`.
- **Tests:**
  - `tests/db/test_portal_people.py` (12): scopes, exclusions, addresses, Arabic in C.UTF-8,
    the cap, `may_name`, no widening by a parameter or header, the create re-check, the admin
    change;
  - an on-behalf address test;
  - a support first-name test;
  - portal 2 and console 1 Vitest tests.
