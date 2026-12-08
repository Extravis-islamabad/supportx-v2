# ADR-057: The licence core is a private, pinned wheel; a refused licence is read-only

- **Status:** Accepted (WP-013 plan approved by Haider 2026-11-02; numbered by the coordinator
  2026-12-08)
- **Deciders:** Haider (Product Owner), through the coordinator; lane B builds, lane C reviews
- **Related:** ADR-009 (Rust licence core, PyO3, Nuitka: unchanged); architecture.md §13.2-13.7;
  D-212 (read-only, never lock-out); D-012 (tool-only helpers); WP-013, WP-014b, WP-014c

## Context

ADR-009 puts signature verification, the hardware fingerprint and the clock check in a Rust
library exposed to Python. This repository is public (the product owner, 2026-11-02), and the
licence core must not be: its source shows exactly what to patch. The product
owner ruled (2026-11-02) that the core lives in a private repository and reaches this one only as
a compiled artifact, and that the signing private key is never in any repository.

## Decision

1. **Where it lives.** `Extravis-islamabad/supportx-licence-core` (private) holds the Rust crate,
   the PyO3 module `supportx_licence` (abi3, Python ≥ 3.12), its typed stub
   `supportx_licence.pyi` (the contract), a dev-only signer and the production signer
   `licence-sign`. No private key of any kind is committed there either (coordinator,
   2026-12-08): tests generate their dev key pair at run time.
2. **Keys.** Production public keys are compiled in by key ID (`prod-2026` first). The dev-test
   key is accepted only by builds with the `dev-keys` feature, with a key given at run time;
   such builds report `build_profile() == "dev"`. Here, a dev build is used only when the
   `licence_allow_dev_core` setting says so, which the settings refuse outside the dev and test
   profiles (rule f: a setting, never a deployment-mode branch). The production signing key
   stays in the product owner's offline vault, encrypted; licences are signed on that machine
   only, never in CI.
3. **How it arrives.** A tag in the private repository builds manylinux_2_28 wheels for x86_64
   and aarch64 and publishes them with SHA-256 sums. This repository pins each wheel's SHA-256 in
   `deploy/licence-core.lock`; an upgrade is a reviewed PR that changes the lock. GitHub artifact
   attestations are not used: the organisation's plan does not offer them for private
   repositories, so the reviewed pin is the integrity check (accepted 2026-12-08).
4. **Public CI needs no private code.** Only `licensing/infra/onprem.py` imports the wheel, and
   only when the licence-file provider starts. Public PR runs test it against a fake that follows
   the stub. One job, `licence-core` in CI, runs on the merge queue and main only, in the
   `licence-build` environment (the only place `LICENCE_CORE_TOKEN` exists): it downloads the
   pinned wheels, checks their SHA-256 and runs the provider's tests against the real wheel.
5. **A refused licence is read-only, never a refusal to start (D-212).** This overrides
   architecture.md §13.6's "Signature invalid: service refuses to start" row. The provider keeps
   the refusal's reason code; every tenant gets `Entitlement.refused_licence()` (every module
   readable, nothing writable); admins see the banner, each start logs and writes a system log
   entry per tenant, and `/ready` warns (informational). The reason code only is shown anywhere,
   never the licence's contents or the fingerprint.
6. **The pre-upgrade check.** A Helm pre-upgrade hook runs `app.modules.licensing.upgrade_check`
   in the new release's image: a release dated after `maintenance_until` fails the upgrade
   before anything changes, with a message naming both dates. No licence file, no release date
   (dev images) and a refused licence pass with a warning.
7. **Maintenance at run time.** The running release holds its own date against
   `maintenance_until` at every start and reload: past it, read-only with `maintenance_expired`
   (D-212), so stepping around the hook never ends writable. The date is a build constant
   (`app/build_info.py`, written from the image's `RELEASE_DATE` build argument), never a setting:
   the chart lets an operator set any `SUPPORTX_*` variable (lane C's #833 review).
   **Known limit until the Nuitka build (ADR-009):** today's images ship Python files, so an
   operator with file access to the image or container could still edit `build_info.py`. The
   constant stops a configuration change from moving the date, not a modified image; the
   compiled build (WP-014c) and signed images (§13.7) close that.

## Consequences

- The licence core can change only through the private repository's reviewed PRs and a reviewed
  lock change here.
- Release images (WP-014c) install the pinned wheel after checking its SHA-256; public images
  have none and run the licence-file provider read-only.
- WP-013 S2b adds the installation binding (fingerprint, installation ID, the clock check with
  its `activated` input from the audit chain's licence-import entry), re-checked every 15 minutes.
