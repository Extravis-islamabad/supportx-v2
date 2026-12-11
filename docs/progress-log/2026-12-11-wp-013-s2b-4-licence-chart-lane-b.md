### 2026-12-11 — WP-013 S2b-4: the licence chart (lane B)

- **Built:** `deploy/helm/supportx/templates/licence.yaml` (licence_file installs only):
  - `<release>-licence-key` and `<release>-licence-seal`, empty and kept (lane C's option A);
  - the licence worker Deployment (`workers.licence_check`) under its own ServiceAccount: `get` on
    the key, `get`/`patch` on the seal, by name; `get` on the kube-system Namespace only (D-213);
  - activation (`workers.licence_activation init`) as a post-install hook Job with hook-only
    RBAC (`get`/`patch` on the key), deleted on success; `licence.activation.onUpgrade=rebind`
    for one upgrade after a lost keystore, any other value refused;
  - the worker's `/healthz` and `/readyz` (ready after its first check, failed or not); its
    kube-API egress and PodMonitor entries; the two Secret-NAME variables allowed by the secret-env
    guard.
- **Docs:** deployment.md, "Licence keystore, worker and activation".
- **Tests:** `tests/test_chart_licence.py` (10): empty kept Secrets, only the worker reads and only
  activation writes the key, the kube-system pin, API pods hold nothing, the hook's shape,
  no activation on an ordinary upgrade, rebind, an unknown command refused. chart-lint green (17
  profiles, golden unchanged); chart + licensing tests 302 pass.
- **Next:** the installer `init` + `up` (connected mode for the POC, Haider 12-11), then #871.
