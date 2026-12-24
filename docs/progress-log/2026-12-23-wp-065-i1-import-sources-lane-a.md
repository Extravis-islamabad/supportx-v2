### 2026-12-23 — WP-065 I1, import sources: the discovery module (lane A)

**Built.**
- **Module:** `discovery` (architecture.md §6.1; ADR-059), on lane C's import core (ADR-061, #988), with its import-linter contract.
- **Migration 0283:** `import_sources` only. Runs are the core's `import_runs` (trigger `scheduled`, source kind `file_drop` or `rest`, a system actor). Tenant-scoped with RLS forced, tenant_id first in every index; the downgrade is refused while a tenant has a source.
- **Service and API:**
  - create, edit, delete and restore a source, with If-Match;
  - run now and dry run, and the scheduler through the core's start_scheduled;
  - one active run per source: a racing tick is a labelled `import_source_busy` skip, never a 500;
  - the connector port reads nothing yet, so a run fails with `import_connector_unavailable` until I2 (file drop) and I3 (REST);
  - each source runs as its own service identity (identity_access Purpose `import`; renaming a person refused). Delete disables the identity and forgets the secret in one transaction; restore makes the identity active again, and the credential stays forgotten.
- Audited (`discovery.*`), support Never, recent sign-in on the credential and run-as routes, integrations' external owner kind `import_source`.
- **Console:** Admin › Import sources: the list, add and edit with the column mapping, and a drawer with run now (and dry run), the write-only credential (cleared after a save), the run-as roles and the runs. Live through `discovery.sources_changed`. Labels in en/ar/ur.

**Tests.**
- Domain units for the sources.
- DB (own throwaway, S3 required): the sources API, the 0283 migration, service identities, the import core and scheduling, workflow run-as, migrations and guard. With the touched modules' units and `tests/test_*.py`: 2,363 passed, 87 skipped.
- Vitest: no raw codes in the list; the credential write-only, sent with If-Match and cleared; run now's dry run; a viewer read-only.

**Next.** At I1's migration turn (after 0284 and 0285): re-point 0283 onto main's head and re-check the shared CHECKs live; the e2e journey (source → run → failure label); lane B's review. Then I2 (file drops) and I3 (REST).
