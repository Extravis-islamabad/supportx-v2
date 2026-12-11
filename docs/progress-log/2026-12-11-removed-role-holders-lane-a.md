### 2026-12-11 — Removed role holders leave the waiting approval (migration 0243, lane A)

- **Migration 0243** (expand only): `work_item_approvals` gets `source_kind` (role, owner, named,
  fallback), `source_role` (the role's code) and `source_ref` (an asset's or CI's ID, by ID only,
  rule e), with checks that a role row names its role and an owner row its record. It also gets
  an index on (tenant_id, approver_id, state). A role's code is made by the server and never
  changes or comes back, so it is as stable as an ID would be (lane B).
- **A change's or release's level** records why each person is on it: named directly (a person
  or a group's member, which wins) or the first role that names them. When a role's holders
  change (a role save, take or assign), each open row of the waiting level whose person no longer
  holds that role, and is not on the level another way, closes (not needed). The close is audited
  (`<type>.approver_removed_from_role`) and announced (the "closed" approval event). With lane B's
  conditions and the coordinator's two:
  - the rows are locked first, as a decision locks its row, so a decision and a removal never
    both win; a decision on a closed row is refused (409);
  - a new holder joins before the one who left goes (a swap), so no fallback opens in between;
  - a level everyone left falls back to the administrators (no holder);
  - the level's rule is applied again: an "all" level may complete, and a majority's 1-to-1 split
    rejects under the tie rule (D-146);
  - decided rows, rows named directly, fallbacks and rows from before 0243 are never closed;
  - a delegate's row goes with the person they act for and stays while that person holds the
    role.
- **Service requests:** asset-owner and CI-owner rows record `source_kind` owner and their asset
  or CI. They are not closed yet (see the known gap and lane B's follow-up).
- **Live:** the "closed" event reaches the person's own channel (their approvals drawer and
  counter refetch) and the record's channel (unit test). Labels in en/ar/ur.
- **Tests:** 10 DB tests (`tests/db/test_approval_removed_role_holders.py`), the P5-05 removal
  test updated to the new behaviour, and a realtime unit test.
