### 2026-12-09 — WP-014c S2: the release pipeline (lane B)

- **Built:** `.github/workflows/release.yml`, plus:
  - the Dockerfile's optional `licence` stage;
  - `deploy/release/` (`install_licence_core.py`, `build_bundle.py`, `release_inputs.py`,
    `image_values.py`, `require_private.sh`, `cosign.pub`);
  - a `cache` input on the shared setup actions (default on; the release build turns it off);
  - the runbook in deployment.md, "Release pipeline".
- **Rulings taken:**
  - Coordinator:
    - standard runners only (`ubuntu-24.04-arm` is a standard runner for public repositories);
    - the private check before every push;
    - unsigned images tagged `unsigned-*`, cleaned up by Haider;
    - one run at a time, never cancelled;
    - main checked by each job's first step as well as by the environment policy.
  - Lane C (blocking): no shared cache; main-only through the environments' branch policy; every
    action pinned by SHA and no `id-token: write`. Not blocking: provenance off, a monthly
    visibility check, no `set -x`.
- **Tests:**
  - `tests/test_release_workflow.py`: 25 tests. Four mutations failed it: a push without the
    private check, an expression inside a script, an unpinned action, a cosign secret in the build
    job.
  - `make installer-test`: 50 tests, including the release scripts and a built-and-signed bundle
    that `supportx-install verify` accepts.
  - actionlint 1.7.7, with ShellCheck, found nothing.
- **Local proof (heavy slot 09:07–09:16Z, no push):**
  - The real arm64 wheel was fetched with the local gh login and matched the lock. The backend and
    worker built with it pass `build_info_check onprem` and report a `release` core.
  - With no context, there's no core and `onprem` fails.
  - A tampered wheel fails the build.
  - The images and the wheel were removed afterwards.
- **Waiting:** Haider's item 79 (create the four private packages); then one approved dispatch as
  the proof.
