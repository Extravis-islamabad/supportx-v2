### 2026-12-09 — values-poc.yaml: the on-prem POC profile (lane B)

- **Why:** Haider's POC target (2026-12-09): one server, 8 vCPU / 32 GB / 200 GB SSD, Ubuntu
  24.04, fully offline, local AI off, and backups on (a bank POC never runs without them).
- **What:** `deploy/helm/supportx/values-poc.yaml`, on top of `values-single-node.yaml`:
  - PostgreSQL 60 GiB with 15 GiB WAL, SeaweedFS 30 GiB, NATS 10 GiB (about 190 GB of 200 with
    the OS, k3s, images and the kept bundle);
  - CloudNativePG backups enabled (Barman Cloud, PITR within 30 days), with the target left empty
    for `supportx-install init` to fill with the bank's own off-server S3 (it refuses to finish
    without one);
  - local AI off.
  - `chart-lint.sh` renders it as the `poc` profile.
  - deployment.md "Profiles" describes it.
- **Checked:** `make chart-lint` passes with the new profile. The render holds the ObjectStore,
  the ScheduledBackup and the 60/15/30/10 GiB sizes.
- **Not pushed:** merge freeze (2026-12-09).
