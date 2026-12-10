### 2026-12-09 — WP-013 S2b-1: the installation record (lane B)

- **Decisions recorded:**
  - D-213: item 76 = (i), the cluster UID plus the installation record; a rebuilt cluster is
    read-only until Extravis re-issues.
  - D-214: the POC on today's images, with a time-limited licence and Nuitka before anything
    paid.
- **Core v0.2.0** (private repo PR #2, lane C approved):
  - the fingerprint `k8s-v1`;
  - `cluster_changed` (read and different) is read-only at once; `cluster_unverified` (unread)
    gets grace;
  - the `cluster_fingerprint` binding;
  - `tools/licence-draft`.
  - serde and serde_core went back to 1.0.228: 1.0.229 was yanked, and 1.0.230 is under two
    weeks old.
- **Migration 0238:**
  - `licence_installation` is a definer-only platform table: one row, no tenant_id, RLS on with
    no policy and no grant;
  - `licence_installation_get()` and `licence_installation_record(...)` are migrator-owned, with
    `search_path` pinned and EXECUTE for the app role only; they take no tenant input and check
    every field;
  - another installation ID is refused, a re-bind keeps the ID;
  - downgrade is refused while a row exists.
  - It's registered in `rls_guard.DEFINER_ONLY_TABLES`, and the ORM model exists for the schema
    check only.
- **Tests:**
  - tests/db/test_licence_installation.py: the app role is refused on every verb, the EXECUTE
    lists are exact, record and read, a re-bind, another ID refused, five field refusals, and a
    tenant session reads the same record.
  - models-match, the RLS guard and the migration heads: 36 passed.
  - test_updated_at_writes: fixed (the model's `updated_at` has `onupdate`).
