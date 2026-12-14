### 2026-12-14 — Release flags through OpenFeature, read from settings (ADR-058, lane C)

QA 12-14 item 4: the POC runs an Enterprise licence, and Admin › Licence and plan lists every Enterprise feature, unbuilt modules included. A licence can't remove features and must stay truthful, so what hides unfinished work is a release flag (architecture.md §16.1). OpenFeature was approved in D-004 but never wired; the coordinator approved this design as ADR-058, with lane B blocking.

- **ADR-058:** release flags are booleans that hide unfinished work. They never gate licensing (entitlements stay truthful) and never branch on deployment mode (rule 5f). One registry, unknown codes false, an in-process provider from settings, no flag service.
- **Backend:**
  - `app/shared/release_flags`: the registry (code, default, owner, label key) and `configure`/`enabled`/`values` on the OpenFeature SDK's in-memory provider, in its own OpenFeature domain.
  - The `release_flags` setting (`SUPPORTX_RELEASE_FLAGS`, JSON).
  - The `system` module mounts `GET /api/v1/release-flags` (signed in, rate-limited, the registry's codes only) and configures the provider at start-up.
- **Helm:** the `releaseFlags` value → `SUPPORTX_RELEASE_FLAGS` on every app pod; golden render updated (the one env var on 7 deployments).
- **Frontend:** `useReleaseFlags` / `useReleaseFlag(code)` in `packages/api-client`. Read once, again on reconnect, and off until loaded, so unfinished work never flashes in.
- **Seeded off:** projects, msp, sandbox, config_as_code, custom_functions, compliance_packs. `esm` (desks) waits for Haider.
- **Dependency:** `openfeature-sdk` 0.11.0 (Apache-2.0, no dependencies; approved in D-004). No frontend OpenFeature package: the hook reads the endpoint.
- **Next:** the licence page splits built features from "coming in a later release" with `useReleaseFlag`, and hides the MSP-customers and desks limit rows while their flags are off (the coordinator's follow-up).
- **Tests:** registry, seed, settings override, unknown codes, a malformed setting and the signed-out 401 (6); the hooks (2); route permissions, API conventions and chart tests pass (54); chart-lint OK with the golden render updated.
