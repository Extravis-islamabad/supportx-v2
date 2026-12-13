### 2026-12-13 — image_values.py takes a registry with a port (lane B)

- **Built:** `deploy/release/image_values.py` refused `localhost:5000/supportx-onprem-backend@…`:
  its repository pattern had no `:`. That's why lane A's trial 6 had to run the rehearsal registry
  on port 80. The registry host may now carry a port (1-5 digits), and only the host may. The path
  after it is still lowercase names and slashes, and the digest is still required.
- **Tests:** test_release_scripts: three registries with a port pass (localhost:5000, a host:443
  with a path, an IP:port). Two ports, a port in the path and an empty port are refused.
  installer-test 173 passed.
- **Follow-up for lane A, if wanted:** ci-rehearsal.sh's `REGISTRY=localhost` (port 80) could use
  any port after this merges. No change to the script here.
- **Not in Monday's POC bundle** (f8c41af9a).
