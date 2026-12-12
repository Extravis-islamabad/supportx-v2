### 2026-12-11 — POC installer: `init`, `up`, the licence commands (lane B)

- **Built** (deploy/installer, standard library only):
  - `install_steps.py`: steps, answers, exit codes 0/1/2, `--json`, the state file;
  - `install_cluster.py`: `init` (pre-flight, pinned helm, k3s from the bundle, our images imported
    under the chart's digest names, Secrets, TLS, backup keys) and `up` (prerequisites, the chart
    without `--wait`, each rollout named, ClamAV line, next commands);
  - `install_licence.py`: `activation-request`, `import-licence`, `first-tenant` (attached
    `kubectl exec`; the one-time password only on the operator's terminal).
- **Rulings:** connected mode for Monday, with our images still from the signed bundle (Haider
  12-11); no read-only exception for the first tenant (the coordinator). `first-tenant`'s backend
  command (`workers.first_tenant`) is its own PR, which lane C blocks.
- **Release:** the bundle's `installer/` now carries every module and `secrets.sh`.
- **Tests:** tests/test_install.py (19); installer 101 pass; release workflow 29 pass.
