# ADR-058: Release flags through OpenFeature, read from settings

- **Status:** Accepted (the coordinator, 2026-12-14, for Haider; lane B blocks the PR)
- **Deciders:** Haider (Product Owner), through the coordinator; lane C builds it
- **Related:** architecture.md §16.1 ("feature flags (OpenFeature) to merge unfinished work
  safely"), CLAUDE.md rule 5f; D-004 (the OpenFeature SDK is an approved addition); QA 12-14
  item 4 (the POC licence page lists unbuilt modules)

## Context

- architecture.md §16.1 names OpenFeature for flags that hide unfinished work, but gives no design.
  D-004 approved the SDK; nothing has used it until now.
- QA 12-14 found the need. The POC runs an Enterprise licence, and Admin › Licence and plan lists
  every Enterprise feature, including modules not built yet (projects, MSP, sandbox, configuration
  as code, custom functions, compliance packs). A licence can't remove features, and it must stay
  truthful. What hides unfinished work is a release flag, not the licence.
- SupportX runs on SaaS, on-prem and air-gapped alike (§1.2). An external flag service would break
  air-gapped installs and add a dependency to every deployment.

## Decision

1. **What a release flag is.** A boolean that says whether a piece of unfinished work is shown
   yet. Release flags:
   - **never gate licensing.** Entitlements (`has_feature`, `check_limit`, `remaining`) stay the
     only gate for what a customer may use, and stay truthful. The licence page still knows every
     feature the edition includes; a flag only decides whether an unbuilt one is shown as
     available or as "coming in a later release";
   - **never branch on deployment mode** (rule 5f). The same flag means the same thing on SaaS
     and on-prem;
   - are **temporary.** A flag is removed once its work ships.
2. **One registry.** Every flag is declared once in `app/shared/release_flags/registry.py`: its
   code, default, owning lane and English label key. A flag code the registry doesn't know is
   `False`, whatever the settings say.
3. **The provider is in process.** OpenFeature's Python SDK (`openfeature-sdk`) with an in-memory
   provider built at start-up from settings: `SUPPORTX_RELEASE_FLAGS`, a JSON object of
   `{code: bool}` set from the Helm value `releaseFlags`. There's no flag service and no network
   call, so SaaS, on-prem and air-gapped all behave alike. A value for an unknown code is
   ignored and logged once at start-up; a malformed setting fails start-up, like any other
   setting.
4. **The API.** `GET /api/v1/release-flags` returns `{code: bool}` for the registry's codes only,
   and needs a signed-in session. Flags are per installation, not per tenant (they describe the
   build, not a customer).
5. **The UI** reads them through `useReleaseFlag(code)` in `packages/api-client`. Flags change
   only with a restart (settings come from the environment), so the client refetches on
   reconnect; no realtime channel.
6. **Seeded off:** `projects`, `msp`, `sandbox`, `config_as_code`, `custom_functions`,
   `compliance_packs`. `esm` (desks) was added off by D-226 (2026-12-15).

## Consequences

- Unfinished work can merge behind a flag (§16.1), and the licence page can show "coming in a
  later release" without lying about the licence.
- A flag that is never removed becomes a hidden configuration switch. The registry's owner column
  says who removes it; a test keeps the registry and the seed in step.
- Changing a flag means changing a Helm value and restarting the API, which is acceptable for
  flags that follow releases, not customers.

## Alternatives considered

- **A flag list hard-coded in the UI:** drifts from the server, and the server can't hide an API.
- **Using entitlements:** breaks rule 5f and makes the licence untruthful.
- **A flag service (flagd, Unleash):** an extra service on every install, and none on air-gapped
  ones without extra work.
