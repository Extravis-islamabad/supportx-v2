### 2026-11-30 — #579 part 2: tenant sign-in addresses by a short job (lane B, D-190, 0213)

**Scope:** ADR-031 plan A, part 2, under Haider's D-190 (option 2) and the coordinator's approval
(migration 0213, conditions 1-4), with lane C's Q3 points on the secret and the pod. Plan:
~/Extravis/plans/wp-579-part2-plan.md.

**Built:**
- **The worker never calls Keycloak:** the consumer marks the tenant pending
  (`sign_in_address_states.wanted_version`) and emits `identity_access.sign_in_addresses.changed`.
  The worker's hourly reconcile schedule is gone.
- **`workers/sign_in_addresses.py` (deploy | cron)**, the only writer, as `supportx-addresses`:
  - an advisory lock, then every tenant read under RLS (the existing `audit_tenant_ids()` for
    the tenant list);
  - a skip, with no Keycloak call, when nothing is pending and the last full check is under an hour
    old;
  - each client's fingerprint checked against the last deploy run's baseline (`drift`: no write);
  - each value validated; additions registered before the write;
  - a re-read before the PUT, refused unless only `redirectUris` and `webOrigins` differ from
    what was checked;
  - removal only of entries the job registered, and none when a tenant was unreadable;
  - one `sign_in_address_runs` row per run; `identity.client_addresses_changed` per tenant changed.
  - Its settings check only the database and issuer, never the API's other secrets. The deploy
    run waits for Keycloak and doesn't block an upgrade when the secret isn't there yet.
- **The Keycloak client:** TLS verified, redirects never followed, the secret read from a file and
  never logged.
- **`GET /identity/sign-in-addresses`** (branding.manage): the state code, live; `failing` after 3
  failed runs in a row.
- **Migration 0213:** two tenant tables under RLS, plus the platform run log (append-only grants).
- **The realm Job** makes `supportx-addresses`: no realm-management role, a 60 s token, FGAP v2 on,
  one Clients view+manage permission on the console and portal for a user policy naming it;
  restored if changed.
- **The chart:** `templates/sign-in-addresses.yaml`:
  - its own ServiceAccount, the hook Job and the CronJob;
  - the Secret as a 0400 read-only file;
  - a locked pod and a NetworkPolicy (DNS, Keycloak, the database; no ingress);
  - the namespace egress base leaves these pods out.
  `secrets.sh` makes the Secret; `make sign-in-addresses` is the dev equivalent.

**Tests:**
- unit: the job's rules (diff guard with a tampered `publicClient`, drift, validation, removal
  rules, no redirect, no secret in logs) 43 with the domain tests;
- the realm Job's account and permission: 4 new tests (plus its 19);
- chart guard tests: 12, covering every profile's secret references, no Role reading secrets, the
  file mount, the pod and the NetworkPolicy;
- chart-lint with kubeconform across every profile, and the golden file updated.
- **Not run here (heavy slot):** the rewritten `tests/db/test_client_addresses.py`, the 0213
  migration test, the full `tests/test_*.py`, and the private-Keycloak integration run.

**Open:**
- the domain screen's state tag (frontend, staged);
- the FGAP v2 JSON shapes confirmed on a private Keycloak 26.8.1;
- where the "failing" alert is delivered beyond the screen and the event (no alerting stack in the
  chart yet; WP-014b S3).
