### 2026-12-09 — REQ-SLA-032: test which SLA would apply (lane A)

**Built** (no migration; one review, lane C for the console):
- Admin › SLA › Policies has "Test which SLA applies". The admin picks an existing record (ID or
  display ID), or fills in sample values (priority, site, group), plus an optional start. The
  result shows:
  - the policy a save at that start would choose, and why (the item's SLA, a condition, or the
    default);
  - every earlier policy checked, with why it did not match (AC2);
  - each target's due moment and when each escalation level would run, in the calendar's own
    zone (AC1).
- One code path (coordinator): the test calls `clock._choose`, the very function a save calls,
  with an optional trace. `policy.match` / `match_for_site` record each policy checked and its
  outcome; a real save passes no trace and is unchanged. Nothing is saved or sent (AC3).
- `POST /sla/record-types/{type}/policies/test` (`sla.manage`): a record the admin may not see
  answers like a missing one (`sla_test_record_not_found`). Unknown fields are refused, and a
  body must give either a record or values, never both.
- A record's snapshot comes through a new `SlaRecordType.test_snapshot` hook that work_items
  fills: the record's own SLA snapshot, after its visibility check.
- Labels in English, Arabic and Urdu.

**Tests:** `tests/db/test_sla_policy_test_api.py`:
- parity: for a condition policy and for the default, the real incident's policy equals the test
  by record and the test by sample values;
- AC2, the checked list with "conditions not met" and the fallback;
- AC1, the dates and zone from a fixed start;
- AC3, no SLA rows and no outbox events written;
- another tenant's record and a missing one give the same 404;
- unknown fields and both-or-neither inputs give 422, and a technician 403.

Console Vitest covers the sample test, the request body, and the result's policy, reason,
target zone and checked list.
