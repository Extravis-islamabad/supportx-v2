### 2026-12-09 — REQ-RUL-026 S1: configuration history and restore (lane A, Release 1)

**Scope (the coordinator, 2026-12-09):**

- In R1: business rules, triggers, routing rules, notification rules and SLA policies.
- Fixed first as its own PR (#862): the workflow audit gaps.
- Post-R1: workflow and life-cycle history, diff and restore.
- No migration: versions live in `field_changes`.

**Backend:**

- `app/shared/history/config.py`:
  - `record_config` writes the whole object on create, and old and new per changed key on each
    save, in the row's transaction.
  - `config_history` rebuilds versions backwards from today's object, over at most 5,000 rows
    (`truncated`), and never across a gap (`gap`: a save written without history). Reorders and
    no-change saves write a marker so the chain stays contiguous.
  - An object older than this release shows the version before its first recorded save
    (`baseline`).
  - `restoring(n)` marks the save inside it as kind `restored`, naming `n`.
- **Secrets are never written** (lane B): before writing, by default for every caller:
  - values under secret-named keys, at any depth, become `{"redacted": true}`;
  - so do the values of secret `{name, value}` header pairs;
  - a URL with user info, a query or a fragment becomes `{"redacted": true, "url": <bare>}`, so
    it is never restored altered.

  A version holding a redacted value is refused (`config_version_redacted`). Known limit:
  substring matching over-redacts (`tokens_used`). That fails safe: the restore refuses.

- **Each kind:** history, a version against today's (sealed values masked as in the object), and
  restore through its own save. So the same permission and today's validation apply, the normal
  outbox event is sent, and the audit entry is `<kind>.restored`.
- **Notification rules:** history keyed by event code across resets. The shipped default is a
  version, and restoring it is a reset. A version naming a removed person or group is refused
  (422 naming the field). A restore that changes nothing is audited `unchanged: true`.

**Console:**

- One History drawer (`pages/admin/ConfigHistoryDrawer.tsx`), on the business rule, trigger,
  routing rule and SLA policy editors and on each notification rule row.
- It shows versions (who, when, how, what changed); one version against today in words
  (conditions as the editor reads them, lists in the language's list format); and Restore,
  which first lists each part's change and then sends If-Match.
- Live through each kind's realtime refresh. Labels in en/ar/ur.

**Tests:**

- DB, test_config_history:
  - AC1 to AC3;
  - a stale 409, and an outdated version refused with nothing saved;
  - the baseline; a gap; a reorder;
  - a redacted placeholder never restored;
  - another tenant's rule 404.
- DB, test_config_history_kinds: a trigger, a routing rule, an SLA policy, and notification
  rules across a reset plus dead IDs.
- Units: redaction shapes.
- Vitest: the drawer flow, a secret, and a gap.
