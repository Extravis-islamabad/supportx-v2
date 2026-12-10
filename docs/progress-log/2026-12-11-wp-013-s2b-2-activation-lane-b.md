### 2026-12-11 — WP-013 S2b-2: activation, the keystore and the CLI (lane B)

- **Cluster identity:** `licensing/infra/cluster.py` reads `kube-system`'s UID with the pod's
  service account. The token is read on every request, since it rotates; any error is a typed
  kind, never an exception.
- **Keystore (lane C's option A):** `infra/keystore.py`.
  - The key Secret is read by API, by name.
  - The seal Secret is read and patched with its resourceVersion.
  - The first key is written only if absent (409 means a conflict, never an overwrite).
  - Names and namespaces are validated.
- **Activation:**
  - `service/activation.py` builds the signed request in licence-draft's format.
  - `init` makes the key and records the installation. A re-run resumes from a key already
    written, and another installation's key is `key_mismatch`.
- **The CLI:** `python -m workers.licence_activation init|rebind|request`. `rebind` runs only
  with an installation recorded and its key gone; a key that could not be read is `key_<error>`.
  JSON goes on stdout, refusals too, and logs go to stderr. `import` arrives with S2b-3's
  licence store.
- **S2b-3 rules (pure):**
  - `domain/binding.py`: the keystore missing after activation is read-only, an unread one only
    an alert; `key_mismatch` (lane C's #870 condition) is read-only. These are written as
    transitions only.
  - `domain/licence_order.py`: anti-rollback by the signed issue date, with `supersedes` on the
    same day.
- **Checks:** 193 licensing unit tests pass; the pre-push set (tests/test_*.py, the licensing DB
  tests, migrations and guard) passes 1285.
- **Next:** S2b-3's licence store (a new migration, at its turn), the 15-minute check in the
  licence worker, and the lock bump to core v0.2.0. Then S2b-4, the chart.
