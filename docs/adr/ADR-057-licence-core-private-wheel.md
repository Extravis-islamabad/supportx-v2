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

## Platform table: the installation record (WP-013 S2b-1, D-213; 0238)

`licence_installation` holds the one installation a database was activated as: its installation
ID, the installation key's public key, the database's copy of the last-seen seal, when the
cluster could not first be verified, and the activation's salted cluster hash.

- **A platform table, not a business table** (rule 5a's stated exception, as ADR-054's platform
  audit chain and the other `DEFINER_ONLY_TABLES` in tooling/rls_guard.py). The installation
  belongs to no tenant: one licence covers the whole install, so there's no `tenant_id`.
- **RLS on, no policy, no grant:** the app role has no verb on the table. It reaches it only
  through two migrator-owned SECURITY DEFINER functions with `search_path` pinned:
  `licence_installation_get()` and `licence_installation_record(...)`. The app role holds EXECUTE
  on them alone, and PUBLIC has none.
- **No tenant input and no tenant data:** neither definer takes a tenant ID or reads any tenant
  table; they touch `licence_installation` only. A tenant's session reads the same single record.
- **One row per database** (a unique index on `(true)`). The record definer refuses another
  installation ID once one exists; a re-bind keeps the ID and replaces the public key. It checks
  every field's shape: a 32-byte key, the seal's prefix and length, the cluster hash as
  `h:<64 hex>`, never a raw UID.
- The private key is never stored here: it lives only in the key Secret (S2b-2).
- Downgrade is refused while an installation exists (rule 5h).

## Every input licensing reads, and who controls it

Rule (coordinator, 2026-12-08, after lane C's #833 review found two): **no operator-controlled
input may loosen licensing.** Each input is build-fixed (in the image, set by Extravis's build),
signed (Extravis's licence key), or operator-controlled (chart values, `SUPPORTX_*` variables via
`app.extraEnv`, files, the database, the host). An operator-controlled input may only make
licensing stricter, or choose between paths that are each still enforced.

| Input | Read by | Controlled by | Can it loosen licensing? |
|---|---|---|---|
| `app/build_info.py` `RELEASE_DATE` (release date; "dev build" when unset) | provider, hook | **build-fixed** | No. Known limit: editable in today's Python images; Nuitka and signed images close it (item 7). |
| Licence file contents (edition, features, limits, term, binding) | verifier → provider | **signed** | No: the core checks the signature before any field is read; the provider reads only the signed fields. |
| Licence core wheel (which keys it knows, release or dev build) | verifier | **build-fixed** (pinned SHA-256, installed by the release pipeline) | No: a dev build of the core is refused unless this is a dev build *and* the setting allows it. Known limit as above for a patched image. |
| `app.profile` / `SUPPORTX_PROFILE` | provider (unsigned path), hook | operator | **Not any more:** unsigned licences and a dev core need a dev build as well as a dev or test profile (fixed in #833). |
| `SUPPORTX_LICENCE_ALLOW_DEV_CORE`, `SUPPORTX_LICENCE_DEV_PUBLIC_KEY` | verifier | operator | **Not any more:** honoured only in a dev build (and refused by Settings outside dev and test). |
| `SUPPORTX_RELEASE_DATE` | nothing | operator | No: removed; the date is build-fixed (fixed in #833). |
| `SUPPORTX_LICENCE_FILE` / `app.licenceSecret` (which file) | provider, hook | operator | No: any file must still verify; a missing or broken one is read-only (D-212). |
| Valkey entitlement cache | entitlement service | operator (Valkey access) | No for licence files: `LicenceFileProvider.cacheable = False`, the licence is never read from Valkey. |
| `SUPPORTX_ENTITLEMENT_CACHE_TTL_SECONDS` | cache | operator | No: staleness only, and not used for licence files. |
| `tenant_subscriptions` rows | `SubscriptionProvider` | Extravis platform tooling (SaaS); an on-prem operator who owns the database | Only through the provider choice (next row), closed by WP-014c. |
| `app.entitlementProvider` / `SUPPORTX_ENTITLEMENT_PROVIDER` | `build_provider` | operator-controlled, **closed by the build-fixed `LICENCE_FILE_REQUIRED`** | No in an on-prem build: the flag makes `build_provider` use the licence file whatever the setting says (logged `entitlement_provider_ignored`); plan rows are never read. SaaS images leave the flag off. |
| `app/build_info.py` `LICENCE_FILE_REQUIRED` | `build_provider`, `is_dev_build` | **build-fixed** (the on-prem bundle build) | No. It also makes the build never a dev build, whatever its date. `tooling/build_info_check.py` refuses an on-prem image without it and a release date, and a SaaS image with it. Known limit as item 7. |
| Usage counts (technicians, assets, desks) | `check_limit` | operator (database) | Partly: counts are live rows; deleting rows lowers the count but also removes the people. Inherent; not a bypass of the signed limit. |
| System clock | term, grace | operator (host) | Today yes (winding the clock back); S2b's signed last-seen check closes it (`clock_rolled_back`, `clock_missing`). |
| Fingerprint sources (host files) | S2b binding | operator (host) | S2b (measured on k3d first, lane C's S2b review). |

**The provider choice (coordinator, 2026-12-08; built 2026-12-09):** no new decision is needed; it
follows the rule above. It was a **release blocker on WP-014c**: a build-fixed `LICENCE_FILE_REQUIRED` in
`app/build_info.py`, set by the on-prem bundle build and unset for SaaS images, makes
`build_provider` use the licence file whatever `SUPPORTX_ENTITLEMENT_PROVIDER` says (a build
constant, not a deployment-mode branch: rule 5f holds), with a test that an on-prem build with
`provider=subscription` never reads plan rows; with no licence file it starts read-only
(`licence_refused`, D-212), never refused. The release pipeline runs
`python -m tooling.build_info_check onprem|saas` inside each image it builds.

## Consequences

- The licence core can change only through the private repository's reviewed PRs and a reviewed
  lock change here.
- Release images (WP-014c) install the pinned wheel after checking its SHA-256; public images
  have none and run the licence-file provider read-only.
- WP-013 S2b adds the installation binding (fingerprint, installation ID, the clock check with
  its `activated` input from the audit chain's licence-import entry), re-checked every 15 minutes.
