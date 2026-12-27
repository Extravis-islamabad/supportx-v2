### 2026-12-23 — WP-066 S2a: the portal's first load carries only its shell's labels (lane C)

## What changed

- **`packages/labels`:**
  - English is registered by each app: `@supportx/labels/full` (the console, every test runner) or `@supportx/labels/first/portal`.
  - In first-load mode a language switch loads only the namespaces in use.
  - S1's namespace loader is included.
- **The portal's first load:** shared, errors, work_items, announcements, files, knowledge and notifications. Six routes bring their own namespaces with their code (`withLabels`). A chunk that fails to load shows the crash page with Reload.
- **Keys moved, names unchanged:**
  - every `errors.*` key into `errors/`;
  - the shell's families (`auth.*`, `reauth.*`, `role.*`, `licence.*`, `entitlement_reason.*`, `limit.*`, `read_only_paused.*`, the MFA reminder keys, `my_assets.title`) into `shared/`.

  A test fails, naming the right folder, if one is added elsewhere.
- **Measured (gzip):**
  - portal first load 790,541 → 669,064 (−15%);
  - Arabic 1,085,898 → 821,505 (−24%);
  - console 940,540 → 951,589 (+1.2%, its split is S2b), with a new budget of 999,000.
