### 2026-12-13 — `up` never names an earlier run's activation refusal (lane B)

- **Built:** the activation hook Job is kept when it fails. A later `up` whose helm failed before
  the hook ran (a rollout timeout, say) read that old Job's log, and reported its refusal (such as
  `rebind_needed`) instead of helm's own error. Lane C's #913 note, item (b). `up` now notes the
  time just before its helm call, and counts the Job only if it was created since then. An older
  kept Job is ignored and left in place for the support bundle.
- **Tests:** a refusal kept from an earlier run gives "helm failed: …" and its log is never
  read; this run's refusals still name themselves (rebind_needed, each ACTIVATION_REFUSED code).
  It fails on main's installer. installer-test 168 passed.
- **Not in Monday's POC bundle** (f8c41af9a).
