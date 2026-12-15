### 2026-12-15 — D-226: ESM desks hidden behind the release flag `esm` (lane C)

Haider's answer (through the coordinator): ESM desks are hidden for the POC with the ADR-058
release flag `esm`, off by default, and nothing is deleted.

- **Server:**
  - `release_flags.released(code)`, a route dependency answering 404 `not_found` while a flag is
    off;
  - the desk add and change routes use it beside their licence guard, and so does the desk
    service;
  - a group can only sit on the IT desk while `esm` is off;
  - the desk list stays readable (records keep their desk, reports name it).
- **Console:** `useEsm()` = the ESM licence AND the flag. It hides the Organisation › Desks tab,
  the group's desk field and the desk in incident and request crumbs.
- **Docs:** D-226.md; ADR-058 §6; deployment.md's list of flags shipped off.

**Tests:**
- unit (6): `released()` off/on and unknown codes, with the registry seeded off;
- DB (3): desk add and change are 404, a group stays on the IT desk, and with the flag on it
  moves;
- vitest: the header crumbs with the flag off;
- browser: `esm-hidden.spec.ts` (no Desks tab, a 404 on a desk write, the IT desk still listed).
