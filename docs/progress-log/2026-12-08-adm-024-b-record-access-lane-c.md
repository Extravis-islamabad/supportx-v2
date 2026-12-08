### 2026-12-08 — ADM-024 (B): why a person may or may not open a record (lane C)

**Built** (no migration; lane B blocks, lane A reviews the work_items parts; coordinator's plan
approval with two conditions):
- `GET /api/v1/<type>/{record_id}/access/{user_id}?action=view|edit&source=any|no_sign_in` on
  incidents, service requests, problems, changes and releases
  (`work_items/api/access_routes.py`, `service/access_explained.py`).
- The verdict is the API's own: `_reason_for`, the same `authorize_stored`, scope filter and
  stage edit rule a GET or a save as that person meets. An edit also needs the record visible
  (`refused_at: view`). AC3.
- Each of the person's grants of the permission is judged on the record by `grant_predicates`
  (the very predicates `scope_filter` ORs), with its origins from `explain_access` (ADM-024 (A)):
  role, group, sign-in mapping. AC1. A refusal names the missing permission, the grants that do
  not reach the record, and the grants a role gives that do not count (dropped). AC2.
- The stage edit rule (REQ-REL-019), when one applies, is named: groups, people, permissions and
  how the person meets it (`explain_rule`).
- Fields withheld from the person (ADR-047) are named only when the asker may see them; others,
  sealed fields included, are counted (`unnamed_fields`). No record value is ever returned
  (coordinator's condition 1).
- The asker needs `roles.manage` and must see the record themselves (404 otherwise, as a GET);
  never a vendor support account. Another tenant's person, or none, is 404 `user_not_found`; a
  deactivated person is explained as `inactive` (condition 2). Audited
  `work_item.access_explained` on the record with the person's ID only.
- identity_access's package root exports `explain_access`, `grant_predicates`, `explain_rule`
  and the explanation types (lane B's interface, ADM-024 (A)).

**Tests:** `tests/db/test_record_access_explained.py`: the AC3 matrix (4 people x 3 records x
view and edit, against a real GET and save as each person), AC1, AC2, the asker-must-see and
tenant 404s, a deactivated person, a sealed field counted and never named, no record value, and
the audit entry.

**Next:** (C) the console page: a person's Access tab ((A)'s endpoint) and a record's "Check
someone's access" ((B)'s), en/ar/ur, RTL.
