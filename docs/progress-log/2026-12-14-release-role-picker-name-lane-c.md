### 2026-12-14 — A release role picker names its holder, never shows an ID (lane C)

QA 12-14 R4-13 (Major, labels rule 5d): on a release's Roles tab, a role picker showed its current holder as a raw user ID (an Administrator saw "01a2078c-…" for Release manager). The picker's options came only from the role's candidate list, which loads when the picker opens, and the current holder needn't be in it.

- **Fix:** the current holder is always one of the picker's options, named from the roles view's own people map (the API already sends it; it masks as every people map does, D-180). The candidates are added when the picker opens. This is the change owner picker's pattern.
- **Test:** a Roles-tab test shows the holder's name and never their ID before the picker opens. It fails without the fix.
- **Checks:** console tsc and eslint; the release suites (51 tests) pass.
