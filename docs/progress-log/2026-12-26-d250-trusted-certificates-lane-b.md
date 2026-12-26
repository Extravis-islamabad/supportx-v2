### 2026-12-26 — D-250: the installation's trusted CA certificates (lane B)

**Scope.** D-250 (Haider, through the coordinator, 12-25 direction, rulings on items 1–10 and the
audit route). DIBPL bid items 47 (trusted certificates) and 61 (LDAPS sign-in). Migration 0291
(booked; re-pointed onto main's head at its queue turn).

**Built.**
- `installation_trusted_certificates` (0291): a platform table (no tenant), soft delete, one live
  row per fingerprint; `enable_platform_rls` (migrations/helpers.py, app/shared/db/rls.py) and the
  rls_guard entry. A narrow definer `platform_audit_integrations_append` (app role only): two
  codes, fixed typed keys (fingerprint, end date, source), never free text.
- Domain rules (integrations/domain/trusted_certificates.py): PEM or DER, a CA only, in date,
  RSA ≥ 2048 or EC ≥ P-256, no SHA-1/MD5, no private key, 64 KB, 20 in the list; one refusal
  refuses the file and names the certificate. `installation_admin_refusal`: a single-tenant
  installation's tenant admins; multi-tenant, the home tenant's (`SUPPORTX_HOME_TENANT_ID`), none
  without one; never a vendor support account or a service identity.
- `app/shared/egress/trust.py`: the list loaded once a minute per process (and at once in the
  process that changed it), merged with the system CAs by the egress client, SMTP, IMAP and SIEM
  syslog-TLS. No code path turns verification off.
- HTTP: `GET/POST/DELETE /api/v1/integrations/trusted-certificates`
  (`integrations.manage_trusted_certificates` plus the installation-admin rule; POST and DELETE ask
  for a recent sign-in; POST takes an Idempotency-Key and the file base64 in JSON). Each change is
  on the platform chain and in the admin's tenant log (`trusted_certificate.added`/`.removed`),
  with a live signal (`integrations.trusted_certificates_changed`).
- Console: "Trusted certificates" on Admin › Integrations: upload, list (subject, issuer, end
  date, the 30-day warning, the fingerprint to compare), remove with a confirm, the sign-in server
  note (about a minute with no new sign-ins), and the refusal's reason for anyone else.
- Operator: `supportx-install trust add --file PATH [--no-apply]` and `trust apply` (the list into
  the sign-in server's trust-store Secret, then a restart); the chart mounts that Secret and sets
  `KC_TRUSTSTORE_PATHS`. Dev: the compose mount and `make keycloak-trust-apply`.
- Labels en/ar/ur; docs/deployment.md "Trusted CA certificates"; `docs/decisions/D-250.md`.

**Tests.** Domain rules and the admin rule (unit); egress trust; installer (`trust add`, `apply`,
refusals, the quiet-window hint); DB: the list, duplicates and the limit, both audits, the
definer refusing anything else, the operator command, and the routes (admin, technician,
multi-tenant home and none); Vitest for the card; and
`tests/federation/test_ldaps_private_ca.py`: a real Keycloak 26.8.1 with the list mounted where
the chart puts it syncs and signs a person in over LDAPS from a directory signed by a trusted
private CA, and refuses one signed by another CA.

**Found.** When Keycloak can't connect to a directory (here: an untrusted certificate), its sync
answers 200 with nobody imported, so the directory page would show a successful sync of nobody.
Pre-existing; proposed for after 8 Jan (check the connection first and show its failure).

**Left for after 30 Jan (allowed by D-250).** The removal dialog's list of TLS connections, the 7-
and 1-day notices, a per-certificate "applied to the sign-in server" status; per-company lists.
