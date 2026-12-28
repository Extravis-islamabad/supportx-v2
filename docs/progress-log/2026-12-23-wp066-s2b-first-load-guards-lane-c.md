### 2026-12-23 — WP-066 S2b: the first-load guards; the console's chunking waits for the demo (lane C)

The coordinator's option B (12-23). No label moves, so it is safe for the 6–8 Jan freeze.

- **Portal:** the shell scan (#1067) now derives its files from the first bundle: everything
  `main.tsx` reaches by static imports, the shared packages followed by the names imported from
  them. A route's `import()` is left out, since its screen loads its own labels. A new piece of
  the shell is scanned without anyone listing it; comments are not code.
- **Console:** a first-load test mode, off by default (`pnpm --filter console test:first-load`).
  It starts from `@supportx/labels/first/console` and fails any test that shows a label outside
  that set. The app itself still registers every label.

Measured for the after-demo decision (label source on main fe4630179, English / Arabic bytes):
1,119,735 / 1,472,072 in all.
- **Biggest namespaces:** work_items 205,045, errors 147,256, identity_access 133,400, audit
  108,351, notifications 94,672, analytics 69,874, shared 65,443, assets 64,673, automation 48,202,
  integrations 42,822, cmdb 33,909.
- **First-load run:** the console suite with only the portal's shell namespaces hit missing
  labels in 953 of 1,669 tests.
- **Keeping the demo path eager:** incidents, requests, changes, problems, releases, tasks and
  home need 11 more namespaces, which leaves only cmdb, integrations and procurement to load
  lazily: 95.7 KB English (8.5%), 124 KB Arabic. Too little to build before the demo.
- **After the demo:** load incidents' labels per tab. Audit, analytics and assets alone are 243 KB
  of English off a technician's first load.
