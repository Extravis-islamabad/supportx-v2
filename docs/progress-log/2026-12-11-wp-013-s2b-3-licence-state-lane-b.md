### 2026-12-11 — WP-013 S2b-3: the licence state and the check (lane B)

- **Migration 0242:** `licence_state`, one definer-only platform row on 0238's pattern. It holds:
  - the accepted licence, at most 64 KB (the definer computes its SHA-256 itself);
  - its order stamp;
  - the last decision, as codes only.

  Downgrade is refused while the row exists.
- **The licence worker** (`workers/licence_check.py`, `service/licence_check.py`), checking
  every 15 minutes, to lane C's five conditions:
  - one runner at a time (an advisory lock);
  - anti-rollback against the seal's stamp before anything is honoured;
  - transitions from the stored decision;
  - the database first, then the seal;
  - one event per tenant, after the commit.
- **The seal Secret** keeps the accepted stamp too.
- **`cluster_changed`** without both hashes is an error, never a silent skip.
- **API processes** (`infra/stored_binding.py`, `domain/stored_decision.py`) read the decision
  at most every 30 s:
  - a deleted row after activation is read-only;
  - a stopped worker becomes grace, then read-only;
  - a failed read keeps the last state;
  - the stored licence wins over the file.
- **`Entitlement.binding_reasons`** gives read-only with `licence_binding` and the worker's
  codes (labels in en/ar/ur).
- **Import:** `--import FILE` is refused when older than the seal's or the database's
  licence. It is audited, then one check runs.
- **The coordinator's tests:**
  - (a) a stored read-only decision reaches the API within 30 s, with no restart;
  - (b) the shipped cache TTL stays at or under 300 s.
- **Docs:** entitlements.md "Where WP-013 plugs in", with lane C's threat notes.
- **Next:** the D-217 upload route (its own PR, no migration), then S2b-4 (the chart).
