### 2026-12-11 — POC: the installer's first tenant and administrator (lane B)

- **Built:** `python -m workers.first_tenant` (run by `supportx-install first-tenant` through an
  attached `kubectl exec` into the index worker's pod, the migrator's):
  - `organization.ensure_tenant`: the tenant once, as the migrator, with its IT desk;
  - `identity_access.bootstrap_first_admin`: the Keycloak organization (alias, tenant_id, the
    confirmed domain), a technician holding tenant_admin, their account in the organization with a
    temporary one-time password (UPDATE_PASSWORD at first sign-in);
  - `KeycloakAdmin.create_organization`.
- **The coordinator's conditions:**
  - the password reaches only the operator's terminal;
  - UPDATE_PASSWORD, and the tenant's MFA policy at sign-in;
  - idempotent per slug, with `--reset-admin` explicit and audited;
  - audit entries `user.created`, `user.role_assigned` and `user.password_reset_forced`, with no
    address in them or in the logs;
  - the domain must be the admin's;
  - it runs after the licence (no read-only exception).
- **Tests:** tests/db/test_first_tenant.py (first run, re-run, reset, audit, nothing logged);
  tests/test_first_tenant_worker.py (7); the backend unit suite passes (1280).
- **After Monday:** a `tenant.provisioned` audit code with its en/ar/ur labels.
