# Accepted dependency advisories

Each entry is a decision. It is ignored in exactly one place, with an expiry the audit target
enforces (`make audit-frontend` fails after the date), and with proof that nothing shipped
contains the package. When the entry goes, remove it here too.

## GHSA-ghv9-86vm-4v8m: cross-spawn >=7.0.0 <7.1.0 (critical)

**What the advisory is:** command injection when spawning batch files on Windows.

**Status:**
- proposed by the coordinator on 2026-12-01, pending Haider's decision;
- ignored in `frontend/pnpm-workspace.yaml` (`auditConfig.ignoreGhsas`) until **2026-12-15**.

**Why it is ignored:** the patched versions, 7.1.0 to 7.1.2, were released on 2026-11-28 and
2026-11-29, under the two-week age rule. After 2026-12-15, cross-spawn is lifted to the latest
7.1.x by an override, and the ignore goes.

**Where it comes from:** in the frontend, dev tools only. These are the 16 paths `pnpm audit` lists,
all through eslint and typescript-eslint:
  - `.>@eslint/js>eslint>cross-spawn`
  - `.>eslint-plugin-react-hooks>eslint>cross-spawn`
  - `.>eslint-plugin-react-refresh>eslint>cross-spawn`
  - `.>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/parser>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/type-utils>@typescript-eslint/utils>@eslint-community/eslint-utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/type-utils>@typescript-eslint/utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/type-utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/utils>@eslint-community/eslint-utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>@typescript-eslint/utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/eslint-plugin>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/parser>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/utils>@eslint-community/eslint-utils>eslint>cross-spawn`
  - `.>typescript-eslint>@typescript-eslint/utils>eslint>cross-spawn`
  - `.>typescript-eslint>eslint>cross-spawn`
  - `packages__eslint-plugin>eslint>cross-spawn`

**Proof that nothing shipped contains it (2026-12-01):**
- **The console and portal:** not in the production dependency graph
  (`pnpm list -r --prod`: 0). `make not-shipped-check` keeps proving this on every audit.
- **The mobile app:**
  - cross-spawn 7.0.6 is in mobile's production dependency graph, through `expo` ->
    `@expo/cli` / `@expo/spawn-async` (Expo's own Node CLI and build tools);
  - the shipped bundles don't include it: `expo export` for iOS and Android, as plain JS and
    as Hermes bytecode, contains no `cross-spawn`, `child_process` or `spawnSync`;
  - the positive controls `AppRegistry` and `centrifuge` are present, so the search does
    find what a bundle holds.
- **Where it runs:** the advisory is Windows-only. Builds run on Linux and macOS.
