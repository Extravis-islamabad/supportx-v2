### 2026-12-14 — Identity and admin pages' channel hooks say what they cover (lane B)

- **Built:** eight console pages' channel hooks now pass `covers` (architecture.md §8.3). On a
  refresh (the first-subscribe catch-up or a lost channel), the hook refreshes those queries itself,
  so no refresh is dropped. Each handler skips its own refresh when the message comes `covered`.
  - ProfilePage (the user record), UsersPage (every user list and record), RolesPage (the roles
    list and each role, by prefix), ServiceAccountsPage, UserAccessDrawer (the person's access and
    resource access), FieldAccessTab, DomainsCard (domains and sign-in addresses, on the tenant
    channel), OrganizationPage (sites).
  - Each file is off `channel-covers-pending.json`, which now lists only lane C's Licence and
    InstanceSettings pages.
- **Checks:** ESLint (the channel-covers rule) and tsc for console; vitest: 11 suites of those
  pages (71 tests) and the ESLint plugin's pending tests (42).
