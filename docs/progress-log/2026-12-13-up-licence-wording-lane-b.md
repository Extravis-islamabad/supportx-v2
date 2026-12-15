### 2026-12-13 — `up` on a licensed server no longer says "ready for a licence" (lane B)

- **Built:** `supportx-install up` ended with "licence worker: checked the installation: ready
  for a licence" and the activation commands every time, so a re-run on a licensed server read as
  if the licence were gone. `up` reads no licence state, so its words now hold either way:
  - the step: "checked the installation: a licence can be imported (an imported licence is
    kept)". Lane C's wording: "stays in force" would be wrong for an expired licence;
  - each next command says when it applies: activation-request "(no licence yet …)",
    import-licence "(no licence yet, or a renewal)", first-tenant "(no tenant yet)".
  - The POC runbook line follows. A status-aware ending (the licence's state from the worker) is
    possible later, but it needs a new licensing call and its DB tests.
- **Tests:** installer-test 167 pass (the step's text, the three next lines).
- **Not in Monday's POC bundle** (f8c41af9a): the POC server's `up` keeps the old wording.
