### 2026-12-09 — ADM-024 (C): explaining access in the console (lane C)

**Built** (no backend, no migration; reviews: lane A for the record mounts, lane B for the identity
screens; the coordinator's approval with two conditions):
- **A person** (Admin › People › a person › Access, `roles.manage` only): "Why they hold this"
  from ADM-024 (A).
  - A switch between everything they could hold and what jobs and mail act with.
  - The blocked reason when they hold nothing; a tenant administrator reads as "every permission"
    (lane B's #834 note).
  - Grants grouped by module, each with its scope, "when a condition holds", and its origins as
    chips: the role, the group, or a sign-in mapping marked "only when they sign in through it".
  - Grants a role gives that do not count, with the reason ("already covered by their … grant").
  - Fields withheld from them, and narrowed resources.
- **A record** (incidents, requests and problems in More actions; changes and releases as a
  button after their status moves, lane A's mount): "Check someone's access" opens a drawer.
  - Pick a person through the existing people search (no new listing, D-180/181 names as
    everywhere), view or change, and the source.
  - The server's verdict in words ("They cannot open it, so they cannot change it: …"), each
    grant reaching the record or not with its origins, the stage rule named, and fields by label
    with "N more you cannot see either".
  - Refetched live on the record's channel.
- **No values:** the screens show field labels only. A custom field shows its admin-given label,
  never its key; a field hidden from the asker is only counted (the coordinator's condition (b)).
- Labels `access_explain.*` in en/ar/ur (third person: "They do not hold this permission"),
  reusing the access families of (A).

**Tests:**
- Vitest `pages/access/access.test.tsx` (7): grouping and origins with no raw code, the tenant
  administrator line, a deactivated person, Arabic right to left, the refusal in words, fields
  by label only (a custom field by its label, never its key), a stage rule named.
- e2e `access-explained.spec.ts` @smoke: on an incident, a requester-only person is refused in
  words and the admin is allowed as tenant administrator; axe.
